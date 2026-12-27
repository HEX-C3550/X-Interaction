"""Bounded collection via visible tabs in one signed-in browser. No direct API calls."""

import json
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
from itertools import count as round_numbers
from urllib.parse import parse_qs, urlencode, urlparse

from playwright.sync_api import Error as NavigationError
from playwright.sync_api import TimeoutError as NavigationTimeout

from debug32 import PROBE
from indexer import tweets, uid, user
from pacing import Cooldown
from passive import operation
from session import same_route, temporary

from . import coverage, like_tools, period, store
from . import diagnostics as diag
from .parents import pending
from .store import ME, OLD, ROOT, now, setting

SCOPES = {
    "feed": {"UserTweetsAndReplies", "UserTweets", "SearchTimeline"},
    "likes": {"Favoriters"},
    "favorites": {"Likes", "UserLikes"},
    "detail": {"TweetDetail", "TweetResultByRestId", "TweetResultsByRestIds"},
}
MODES = (
    "account",
    "all",
    "likes",
    "detail",
    "feed",
    "context",
    "parents",
    "profiles",
    "favorites",
)


def options(body):
    mode = body.get("mode", "all")
    if mode not in MODES:
        raise ValueError("请选择有效的补采模式")

    def number(key, default, label, low, high):
        raw = str(body.get(key, default)).strip()
        if not raw.isdecimal() or len(raw) > 10 or not low <= int(raw) <= high:
            raise ValueError(f"{label}请填写 {low}～{high} 的整数")
        return int(raw)

    start, end = period.validate(body.get("start", ""), body.get("end", ""))
    handle = ""
    days = number("days", 30, "最近天数", 0, 3650)
    if mode in ("favorites", "account"):
        days = 0
    if mode in ("profiles", "account"):
        raw = str(body.get("handle", "")).strip().removeprefix("@")
        handle = user(raw)
        if mode == "account" and not handle:
            raise ValueError("请输入要采集的 @用户名")
        if raw and (
            not handle
            or handle
            in (
                ME,
                "i",
                "messages",
                "settings",
                "home",
                "notifications",
                "search",
                "explore",
                "login",
                "compose",
                "account",
                "chat",
                "logout",
                "signup",
            )
        ):
            raise ValueError("请输入对方的 @用户名，留空按互动量选人")
        if days and not start and not end:
            start = (
                (datetime.now(timezone.utc) - timedelta(days=days - 1))
                .date()
                .isoformat()
            )
    return dict(
        handle=handle,
        skip=like_tools.rule(body.get("skip", "off")),
        start=start,
        end=end,
        mode=mode,
        days=days,
        limit=number("limit", 6, "每批数量", 0, 9_999_999_999),
        parallel=1
        if mode == "favorites"
        else number("parallel", 1, "同时采集页数", 1, 3),
        rounds=number("rounds", 60, "最多观察轮数", 0, 9_999_999_999)
        if mode in ("favorites", "account")
        else 14,
    )


def candidates(c, mode, days, limit, start="", end="", skip="off", handle=""):
    # Zero means one pass over the current queue, never a polling loop.
    cap = limit or -1
    if start or end:
        days = 0
    today = datetime.now(timezone.utc)
    if mode == "account":
        if not handle:
            raise ValueError("请输入指定账号")
        return [("account_home", handle, None), ("account_replies", handle, None)]
    since = (today - timedelta(days=days - 1)).date().isoformat() if days else ""
    me = c.execute("select k from user_aliases where handle=?", (ME,)).fetchone()
    if not me:
        return []
    if mode == "favorites":
        # The newest likes may not exist in the archive at all.
        return [("favorites", "mine", None)]
    if mode == "profiles":
        return like_tools.profiles(c, me[0], cap, start, end, handle)
    if mode == "parents":
        return [
            ("parents", i, None)
            for i in pending(
                c, me[0], days=days, web=True, limit=cap, start=start, end=end
            )
        ]
    jobs = []
    for kind in ["likes", "detail"] if mode == "all" else [mode]:
        if kind == "feed":
            continue
        # Refresh historical observations periodically. Counts are hints, not proof of completeness.
        count = {"likes": "t.likes", "detail": "t.replies", "context": "null"}[kind]
        where = {
            "likes": coverage.OPEN,
            "detail": """(t.replies is null or t.replies>(
                select count(*) from tweets child where child.parent=t.i
                and child.u is not null and child.conflict=0 and coalesce(child.target,t.u)=t.u))""",
            "context": """t.parent is not null and t.conv is null and not exists(select 1 from tweets p where p.i=t.parent and (p.root=1 or p.conv is not null))""",
        }[kind]
        joins = (
            coverage.JOINS
            if kind == "likes"
            else "left join collection_progress p on p.mode=:kind and p.i=t.i"
        )
        ready = (
            coverage.WEB_READY
            if kind == "likes"
            else f"(p.i is null or p.at<:cutoff or coalesce({count},0)>coalesce(p.expected,0))"
        )
        prior = "wp.i" if kind == "likes" else "p.i"
        sql = f"""select t.i,t.created,{count} expected from tweets t
   {joins}
   where t.u=:me and coalesce(t.kind,'')!='repost' and coalesce(t.created,'')>=:since and {period.RANGE_SQL} and {where}
   and {ready}
   order by case when {prior} is null then 0 else 1 end,
   case when {count}>0 then 0 when {count} is null then 1 else 2 end,
   t.created desc,t.i desc limit :cap"""
        omit = (
            like_tools.deferred(c, me[0], skip, start, end)
            if kind == "likes"
            else set()
        )
        rows = c.execute(
            sql,
            dict(
                kind=kind,
                me=me[0],
                since=since,
                cutoff=(today - timedelta(days=1)).isoformat(),
                cap=limit + len(omit) if limit else -1,
                start=start,
                end=end,
            ),
        )
        jobs.append(
            [(kind, r["i"], r["expected"]) for r in rows if r["i"] not in omit][
                : limit or None
            ]
        )
    # Interleave detail and liker jobs; bound iteration by rows, not the input number.
    return [
        group[n]
        for n in range(max(map(len, jobs), default=0))
        for group in jobs
        if n < len(group)
    ][: limit or None]


def tweet_records(data):
    for t, h in tweets(data):
        i = uid(t.get("id_str"))
        if (
            not i
            or t.get("retweeted_status_result")
            or t.get("full_text", "").startswith("RT @")
        ):
            continue
        yield dict(
            type="tweet",
            tweet_id=i,
            author_handle=h,
            author_id=uid(t.get("user_id_str")),
            created_at=t.get("created_at"),
            parent_tweet_id=uid(t.get("in_reply_to_status_id_str")),
            reply_target=user(t.get("in_reply_to_screen_name")),
            target_id=uid(t.get("in_reply_to_user_id_str")),
            conversation_id=uid(t.get("conversation_id_str")),
            quoted_tweet_id=uid(t.get("quoted_status_id_str")),
            like_count=t.get("favorite_count"),
            reply_count=t.get("reply_count"),
            repost_count=t.get("retweet_count"),
        )


def likers(data, i):
    # Only timeline user entries. Nested profiles, authors and recommendations do not imply likes.
    if isinstance(data, list):
        for obj in data:
            yield from likers(obj, i)
    elif isinstance(data, dict):
        entry = data.get("entryId", "")
        if entry:
            if not entry.startswith("user-"):
                return
            item = (data.get("content") or {}).get("itemContent") or {}
            result = (item.get("user_results") or {}).get("result") or {}
            num = uid(result.get("rest_id"))
            core = result.get("core") or result.get("legacy") or {}
            h = user(core.get("screen_name"))
            if (
                num
                and entry == "user-" + num
                and h
                and not item.get("promotedMetadata")
            ):
                yield dict(
                    type="likes",
                    tweet_id=i,
                    author_handle=h,
                    author_id=num,
                    display_name=core.get("name"),
                )
            return
        for value in data.values():
            if isinstance(value, (dict, list)):
                yield from likers(value, i)


def matches_like(url, i):
    try:
        params = json.loads(parse_qs(urlparse(url).query).get("variables", ["{}"])[0])
        return uid(params.get("tweetId")) == i
    except (ValueError, TypeError, AttributeError):
        return False


POST_ERROR = r"""()=>{
 const root=document.querySelector('[role=dialog]') || document.querySelector('[data-testid=primaryColumn]') || document.querySelector('main,[role=main]') || document.body
 const card='article,[role=article],[data-testid=tweet],[data-testid=tweetText],[data-testid=UserCell],aside,nav'
 const visible=e=>e.getClientRects().length && !e.closest(card)
 const messages=[...root.querySelectorAll('span,h1,h2,div,p')].filter(e=>!e.childElementCount && visible(e)).map(e=>e.innerText.trim())
 if(messages.some(t=>/^(rate limit exceeded|too many requests|已超出请求限制|访问频率过高)/i.test(t)))return 'PAGE_RATE_LIMIT'
 if(messages.some(t=>/^(verify you are human|验证您是真人)/i.test(t)))return 'AUTH_REQUIRED'
 const generic=messages.some(t=>/^(出了点问题|something went wrong)/i.test(t))?'PAGE_UNAVAILABLE':null
 if(root.querySelector('article,[role=article],[data-testid=tweet],[data-testid=UserCell]'))return generic
 const missing=/^(?:404(?: not found)?|(?:hmm[.…, ]*)?this (?:page|post|tweet) (?:doesn['’]t exist|has been deleted|was deleted)|(?:[唔嗯][.…，, ]*)?(?:此|这[个条篇]|该)(?:页面|网页|帖子|贴文|推文|帖)(?:不存在|已被删除|已删除)|找不到(?:此|该)(?:页面|帖子|推文))(?:$|[。.！! ])/i
 const notice=t=>missing.test(t) || /^(?:没有找到结果|未找到结果|没有搜索结果|未找到相关结果|未找到任何结果|no results(?: found)? for\b|no results found\b)/i.test(t)
 return messages.some(notice) || root.innerText.split(/\r?\n/).some(line=>notice(line.trim())) ? 'POST_MISSING' : generic
}"""

READ = (
    """(scroll)=>{"""
    + (ROOT / "extension/parser.js").read_text("utf8")
    + ";\n"
    + (ROOT / "extension/relations.js").read_text("utf8")
    + """
const r=XParse.route(location.pathname)
if(!r)return {rows:[],moved:false}
const list=r.page==='likes', zone=list?XParse.likeZone():document.querySelector('[data-testid=primaryColumn],main,[role=main]')
if(!zone)return {rows:[],moved:false}
const cells=[...zone.querySelectorAll(list?XParse.cells:'article,[role=article],[data-testid=tweet]')]
const relations=new Map()
if(!list) for(const card of cells) {
 const item=XRelation(card)
 if(item)relations.set(item.id,relations.has(item.id)&&relations.get(item.id)!==item.parent?null:item.parent)
}
const rows=cells.map(e=>{
 const row=XParse.parse(e,r,zone)
 if(!list && row?.type==='tweet'){
   const parent=relations.get(row.tweet_id)
   if(parent && !row.parent_tweet_id){
     row.parent_tweet_id=parent
     row.post_type='reply'
     delete row.missing.parent_tweet_id
     delete row.missing.post_type
     row.parent_evidence='rendered.reply_to_results'
   }
 }
 return row
}).filter(x=>x&&x.type!=='failure')
const limited=/rate limit exceeded|too many requests|verify you are human|已超出请求限制|访问频率过高|出了点问题|something went wrong/im.test(zone.innerText.slice(0,2500))
let moved=false,position=null
if(scroll&&!limited&&rows.length&&(r.page==='favorites'||!zone.querySelector('[role=progressbar]'))){
 let box=document.scrollingElement
 if(r.page==='favorites'){
  for(let node=cells[0]?.parentElement;node&&node!==document.body;node=node.parentElement){
   if(node.scrollHeight>node.clientHeight+1&&/auto|scroll|overlay/.test(getComputedStyle(node).overflowY)){box=node;break}
  }
 }
 if(list){
  let node=cells.find(x=>XParse.parse(x,r,zone)?.type==='likes')?.parentElement
  while(node&&node!==document.body){
   if(node.scrollHeight>node.clientHeight+1&&/auto|scroll|overlay/.test(getComputedStyle(node).overflowY)){box=node;break}
   if(node===zone&&zone.matches('[role=dialog],[aria-modal=true]')){box=null;break}
   node=node.parentElement
  }
 }
 if(box)position=box.scrollTop
 if(box&&box.scrollTop+box.clientHeight<box.scrollHeight-2){
  moved=true;box.scrollBy({top:box.clientHeight*.72,behavior:'smooth'})
 }
}
return {rows,moved,limited,position}
}"""
)


def dated_feed(start, end, handle=ME):
    query = [f"from:{handle}", "-filter:retweets"]
    if start:
        query.append("since:" + start)
    if end:
        query.append("until:" + period.next_day(end))
    return "https://x.com/search?" + urlencode({"q": " ".join(query), "f": "live"})


def expected_page(actual, wanted):
    if urlparse(wanted).path.lower().rstrip("/") == f"/{ME}/likes":
        return same_route(actual, wanted) or same_route(
            actual, "https://x.com/i/history/likes"
        )
    if not same_route(actual, wanted):
        return False
    if urlparse(wanted).path != "/search":
        return True
    return parse_qs(urlparse(actual).query).get("q") == parse_qs(
        urlparse(wanted).query
    ).get("q")


class Halt(Exception):
    pass


class MissingPost(Exception):
    pass


class DeferredPage(Exception):
    pass


def account_details(c, opts):
    # Rebuild after both timeline pages so newly discovered posts are eligible.
    return [
        ("account_detail", i, n)
        for i, n in c.execute(
            f"""
        select t.i,t.replies from tweets t join user_aliases a on a.k=t.u
        left join tweets b on b.i=t.parent
        left join collection_progress p on p.mode='account_detail' and p.i=t.i
        where a.handle=:handle and t.conflict=0 and coalesce(t.kind,'') not in ('repost','unavailable')
        and {period.RANGE_SQL}
        and (p.i is null or julianday(p.at)<julianday('now','-1 day') or t.replies>coalesce(p.expected,0))
        and ((t.parent is not null and b.u is null)
          or (t.parent is null and coalesce(t.root,0)=0 and coalesce(t.conv,'')<>t.i)
          or t.replies is null or t.replies>(select count(*) from tweets r where r.parent=t.i and r.u is not null and r.conflict=0))
        order by (p.i is null) desc, (t.parent is not null and b.u is null) desc,
        (t.replies>0) desc,t.created desc,t.i desc limit :cap
    """,
            dict(opts, cap=opts["limit"] or -1),
        )
    ]


class Automatic:
    def __init__(self, svc, done, opts):
        self.s = svc
        self.done = done
        self.opts = opts
        self.progress = dict(
            **opts, state="starting", processed=0, likes=0, replies=0, records=0
        )
        self.progress.pop("handle", None)
        self.pending = []
        self.blocked = None
        self.workers = [self]

    def publish(self, state):
        self.progress["state"] = state
        diag.state["automatic"] = self.progress.copy()
        diag.log("automatic." + state, **self.progress)

    def guard(self):
        if self.done.is_set():
            raise Halt("stopped")
        if self.opts.get("pause_requested"):
            raise Halt("paused")
        for worker in self.workers:
            if worker.blocked:
                self.progress["page"] = getattr(worker, "kind", None)
                raise Halt(worker.blocked)
        with self.s.lock:
            if setting(self.s.c, "task") != "running":
                raise Halt("paused")

    def wait(self, page, ms):
        while ms > 0:
            self.guard()
            page.wait_for_timeout(min(250, ms))
            ms -= 250
        self.guard()

    def throttle(self, headers, op):
        self.cool.note(headers)
        self.progress["retry_after"] = self.cool.until
        self.blocked = "SERVER_HTTP_429"
        diag.log(self.blocked, operation=op, scope=self.scope)

    def received(self, res):
        url = urlparse(res.url)
        if url.hostname not in ("x.com", "api.x.com"):
            return
        op = (
            url.path.rstrip("/").split("/")[-1]
            if self.scope == "favorites"
            else operation(url.path)
        )
        doc = (
            res.request.resource_type == "document"
            and res.request.frame == self.page.main_frame
        )
        if not doc and op not in SCOPES[self.scope]:
            return
        if res.status == 429:
            self.throttle(res.headers, op)
            return
        if res.status in (401, 403):
            self.blocked = "AUTH_REQUIRED"
            return
        if doc or res.status != 200:
            return
        if self.scope == "likes" and not matches_like(res.url, self.i):
            return
        if "json" not in res.headers.get("content-type", "").lower():
            return
        self.pending.append(res)

    def parse_loaded(self):
        rows = []
        while self.pending:
            res = self.pending.pop(0)
            try:
                data = res.json()
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            for err in data.get("errors") or []:
                if err.get("code") == 88:
                    self.throttle(res.headers, operation(urlparse(res.url).path))
                if err.get("code") in (32, 326):
                    self.blocked = "AUTH_REQUIRED"
            rows.extend(
                likers(data, self.i) if self.scope == "likes" else tweet_records(data)
            )
        return rows

    def scan(self, page, kind, i):
        self.kind = kind
        self.scope = (
            "detail" if kind in ("context", "parents", "account_detail") else kind
        )
        if kind in ("profiles", "account_home", "account_replies"):
            self.scope = "feed"
        self.i = i
        self.pending.clear()
        self.cool = Cooldown(OLD, scope=self.scope)
        if self.cool.clock() < self.cool.until:
            self.progress["retry_after"] = self.cool.until
            raise Halt("LOCAL_COOLDOWN")
        route = (
            "with_replies"
            if kind == "feed"
            else "status/" + i + ("/likes" if kind == "likes" else "")
        )
        url = "https://x.com/" + ME + "/" + route
        start, end = self.opts.get("start", ""), self.opts.get("end", "")
        if kind == "profiles":
            url = (
                dated_feed(start, end, i)
                if start or end
                else "https://x.com/" + i + "/with_replies"
            )
        if kind == "favorites":
            url = "https://x.com/" + ME + "/likes"
        if kind == "feed" and (start or end):
            url = dated_feed(start, end)
        if kind == "parents":
            url = "https://x.com/i/status/" + i
        if kind == "account_detail":
            url = "https://x.com/" + self.opts["handle"] + "/status/" + i
        if kind in ("account_home", "account_replies"):
            url = (
                "https://x.com/"
                + i
                + ("/with_replies" if kind == "account_replies" else "")
            )
        self.progress["page"] = kind
        if kind in ("account_home", "account_replies"):
            self.progress["round"] = 0
        self.publish("loading")
        page.on("response", self.received)
        try:
            self.guard()
            post = kind in ("detail", "likes", "context", "parents", "account_detail")
            try:
                nav = page.goto(url, wait_until="domcontentloaded", timeout=35000)
            except NavigationTimeout:
                self.guard()
                if any(
                    path in page.url
                    for path in ("/i/flow/", "/account/access", "/login")
                ):
                    raise Halt("AUTH_REQUIRED")
                raise DeferredPage("timeout") from None
            except NavigationError as error:
                self.guard()
                if "net::ERR_" in str(error) and not page.is_closed():
                    raise DeferredPage("page_error") from None
                raise
            seen = set()
            sent = set()
            confirmed = set()
            idle = 0
            rounds = (
                self.opts.get("rounds", 60)
                if kind in ("favorites", "account_home", "account_replies")
                else 14
            )
            previous_frame = None
            for n in range(rounds) if rounds else round_numbers():
                yield 1800 if n else 2200
                self.guard()
                if (
                    "/i/flow/" in page.url
                    or "/account/access" in page.url
                    or "/login" in page.url
                ):
                    raise Halt("AUTH_REQUIRED")
                if post and urlparse(page.url).hostname == "x.com":
                    if nav and nav.status in (404, 410) and expected_page(nav.url, url):
                        raise MissingPost("HTTP_" + str(nav.status))
                    problem = page.evaluate(POST_ERROR)
                    self.guard()
                    if problem == "POST_MISSING":
                        raise MissingPost(problem)
                    if problem == "PAGE_UNAVAILABLE":
                        if n < 2:
                            continue
                        raise DeferredPage("page_error")
                    if problem:
                        raise Halt(problem)
                if not expected_page(page.url, url):
                    if n < 3:
                        continue
                    if post and page.url in (
                        "about:blank",
                        "chrome-error://chromewebdata/",
                    ):
                        raise DeferredPage("blank")
                    if kind == "likes" and expected_page(
                        page.url, url.removesuffix("/likes")
                    ):
                        snap = page.evaluate(PROBE)
                        if (
                            snap["login"]
                            or snap["challenge"]
                            or {h for _, h in snap["evidence"]} != {ME}
                        ):
                            raise Halt("AUTH_REQUIRED")
                        raise MissingPost("LIKES_REDIRECT")
                    raise Halt(
                        "FAVORITES_REDIRECT" if kind == "favorites" else "PAGE_REDIRECT"
                    )
                snap = page.evaluate(PROBE)
                names = {h for _, h in snap["evidence"]}
                if snap["login"] or snap["challenge"] or names and names != {ME}:
                    raise Halt("AUTH_REQUIRED")
                if not names:
                    if n < 4:
                        continue
                    if post and page.evaluate("()=>!document.body?.innerText.trim()"):
                        raise DeferredPage("blank")
                    raise Halt("AUTH_REQUIRED")
                rows = self.parse_loaded()
                self.guard()
                frame = page.evaluate(
                    READ, (not rounds or n + 1 < rounds) and kind != "parents"
                )
                if not expected_page(page.url, url):
                    raise Halt(
                        "FAVORITES_REDIRECT" if kind == "favorites" else "PAGE_REDIRECT"
                    )
                if frame.get("limited") and not post:
                    raise Halt("PAGE_UNAVAILABLE")
                if kind in ("account_home", "account_replies"):
                    # Preserve identified direct parents from the same public timeline.
                    # Recommendations and unrelated posts are not target accounts.
                    parents = {
                        r["parent_tweet_id"]
                        for r in rows + frame["rows"]
                        if r.get("parent_tweet_id")
                        and user(r.get("author_handle")) == i
                        and period.matches(
                            r["tweet_id"], r.get("created_at"), start, end
                        )
                    }
                if kind == "favorites":
                    # Never treat embedded quotes or off-screen recommendations as likes.
                    # Structured IDs can enrich a matching visible permalink only.
                    details = {
                        (r["tweet_id"], r.get("author_handle")): r
                        for r in rows
                        if r.get("author_id")
                    }
                    rows = []
                    for card in frame["rows"]:
                        if card.get("type") != "tweet":
                            continue
                        k = (card["tweet_id"], card.get("author_handle"))
                        card["author_id"] = details.get(k, {}).get("author_id")
                    self.progress["round"] = n + 1
                    self.progress["scrolls"] = self.progress.get("scrolls", 0) + int(
                        frame["moved"]
                    )
                    self.progress["visible"] = self.progress.get("visible", 0) + len(
                        frame["rows"]
                    )
                batch = []
                before = len(seen)
                for row in rows + frame["rows"]:
                    if row["type"] == "likes":
                        if kind != "likes" or row["tweet_id"] != i:
                            continue
                        key = row["author_handle"].lower()
                    elif row["type"] == "tweet" and kind != "likes":
                        key = row["tweet_id"]
                        if (
                            kind == "feed"
                            and (start or end)
                            and (
                                user(row.get("author_handle")) != ME
                                or not period.matches(
                                    key, row.get("created_at"), start, end
                                )
                            )
                        ):
                            continue
                        if kind == "favorites" and (
                            not user(row.get("author_handle"))
                            or not period.matches(
                                key, row.get("created_at"), start, end
                            )
                        ):
                            continue
                        if (
                            kind == "profiles"
                            or (
                                kind in ("account_home", "account_replies")
                                and key not in parents
                            )
                        ) and (
                            user(row.get("author_handle")) != i
                            or not period.matches(
                                key, row.get("created_at"), start, end
                            )
                        ):
                            continue
                        if kind == "parents" and key != i:
                            continue
                        if row.get("parent_evidence") == "rendered.reply_to_results":
                            # The DOM mention may name another participant. Use the verified parent.
                            row.pop("reply_target", None)
                        # A visible "replying to" line can include multiple mentions.
                        if (
                            not row.get("parent_tweet_id")
                            and key in seen
                            and not row.get("liked_by_me")
                        ):
                            continue
                    else:
                        continue
                    signature = (
                        key,
                        row.get("parent_tweet_id"),
                        row.get("conversation_id"),
                        row.get("author_id"),
                        row.get("liked_by_me"),
                    )
                    if signature in sent:
                        continue
                    sent.add(signature)
                    if key not in seen:
                        self.progress["likes"] += int(kind == "likes")
                    if row.get("parent_tweet_id") and key not in confirmed:
                        confirmed.add(key)
                        self.progress["replies"] += 1
                    seen.add(key)
                    batch.append(row)
                if kind in ("profiles", "favorites") and batch:
                    self.guard()
                    with self.s.lock:
                        with self.s.c:
                            me = store.person(self.s.c, ME)
                            if kind == "favorites":
                                added = like_tools.save_given(self.s.c, me, batch)
                                self.progress["added"] = (
                                    self.progress.get("added", 0) + added
                                )
                                self.progress["records"] += added
                                nmatch = like_tools.match_profile(
                                    self.s.c, me, None, batch
                                )
                            else:
                                nmatch = like_tools.match_profile(
                                    self.s.c, me, i, batch
                                )
                        if nmatch or (kind == "favorites" and added):
                            self.s.changed()
                    self.progress["scanned"] = (
                        self.progress.get("scanned", 0) + len(seen) - before
                    )
                    self.progress["matched"] = self.progress.get("matched", 0) + nmatch
                    self.progress["records"] += nmatch
                    if kind == "profiles":
                        self.publish("saving")
                    batch = []
                for pos in range(0, len(batch), 100):
                    result = self.s.sync(
                        dict(
                            page={
                                "detail": "status",
                                "likes": "likes",
                                "feed": "with_replies",
                            }[self.scope],
                            records=batch[pos : pos + 100],
                        ),
                        "automatic",
                    )
                    if not result["ack"]:
                        raise Halt("paused")
                    self.progress["records"] += len(batch[pos : pos + 100])
                if batch:
                    self.publish("saving")
                if kind == "parents" and (i in confirmed or n >= 3):
                    break
                moved = frame["moved"]
                if kind in ("favorites", "account_home", "account_replies"):
                    # A blocked scroll container may accept scrollBy but never move.
                    current_frame = (
                        frame.get("position"),
                        tuple(r.get("tweet_id") for r in frame["rows"]),
                    )
                    moved = moved and current_frame != previous_frame
                    previous_frame = current_frame
                idle = idle + 1 if len(seen) == before and not moved else 0
                if kind in ("favorites", "account_home", "account_replies"):
                    self.progress["round"] = n + 1
                    self.publish("scrolling")
                if idle >= (4 if kind == "favorites" else 2 if seen else 4):
                    break
            self.guard()
            if kind == "favorites" and not self.progress.get("visible"):
                raise Halt("FAVORITES_EMPTY")
            if (
                kind in ("detail", "account_detail", "context", "parents")
                and i not in seen
            ):
                raise DeferredPage("blank")
            return len(seen)
        finally:
            page.remove_listener("response", self.received)

    def record(self, job, count, missing=None, deferred=None):
        kind, i, expected = job
        state = "observed" if count else "unresolved"
        if kind == "likes" and count and expected and count < expected:
            state = "partial"
        if missing:
            state = "not_found"
            self.progress["not_found"] = self.progress.get("not_found", 0) + 1
            self.progress["last_missing"] = missing
        if deferred:
            state = deferred
            self.progress[state] = self.progress.get(state, 0) + 1
        elif not count and not missing:
            self.progress["unresolved"] = self.progress.get("unresolved", 0) + 1
        with self.s.lock, self.s.c:
            self.s.c.execute(
                "insert or replace into collection_progress values(?,?,?,?,?,?)",
                (kind, i, now(), state, count, expected),
            )
        self.progress["processed"] += 1
        self.progress["page"] = kind
        self.publish(state)
        self.failures = (
            self.failures + 1 if deferred in ("timeout", "page_error") else 0
        )
        if self.failures >= 5:
            raise Halt("REPEATED_NETWORK_ERRORS")

    def group(self, jobs):
        # Playwright's sync event loop dispatches responses for all tabs during waits.
        with ExitStack() as listeners:
            active = []
            for worker, job in zip(self.workers, jobs):
                if job[0] == "likes":
                    with self.s.lock:
                        target = coverage.web_target(self.s.c, job[1])
                        if not target or not self.s.reserve_likers(job[1]):
                            self.progress["skipped"] = (
                                self.progress.get("skipped", 0) + 1
                            )
                            continue
                        job = ("likes", job[1], target[0])
                        listeners.callback(self.s.release_likers, job[1])
                steps = worker.scan(worker.page, *job[:2])
                active.append((job, listeners.enter_context(closing(steps))))
            first = True
            while active:
                waiting = []
                delay = 0
                for job, steps in active:
                    if first and waiting:
                        self.wait(self.page, 900)
                    self.guard()
                    try:
                        delay = max(delay, next(steps))
                    except StopIteration as result:
                        self.record(job, result.value)
                    except MissingPost as error:
                        self.guard()
                        self.record(job, 0, str(error))
                    except DeferredPage as error:
                        self.guard()
                        self.record(job, 0, deferred=str(error))
                    except Halt:
                        if not any(w.blocked for w in self.workers):
                            self.progress["page"] = job[0]
                        raise
                    else:
                        waiting.append((job, steps))
                first = False
                active = waiting
                if active:
                    self.wait(self.page, delay)

    def run(self, page):
        self.page = page
        mode = self.opts["mode"]
        try:
            self.guard()
            jobs = []
            if mode in ("all", "feed"):
                jobs.append(("feed", "profile", None))
            with self.s.lock:
                jobs.extend(
                    candidates(
                        self.s.c,
                        mode,
                        self.opts["days"],
                        self.opts["limit"],
                        self.opts.get("start", ""),
                        self.opts.get("end", ""),
                        self.opts.get("skip", "off"),
                        self.opts.get("handle", ""),
                    )
                )
            self.progress["planned"] = len(jobs)
            self.failures = 0
            with ExitStack() as tabs:
                if mode == "account":
                    for job in jobs:
                        if self.progress["processed"]:
                            self.wait(page, 3600)
                        self.group([job])
                    with self.s.lock:
                        jobs = account_details(self.s.c, self.opts)
                    self.progress["planned"] += len(jobs)
                if jobs and jobs[0][0] == "feed":
                    self.group([jobs.pop(0)])
                width = min(len(jobs), self.opts.get("parallel", 1))
                for _ in range(1, width):
                    self.guard()
                    worker = Automatic(self.s, self.done, self.opts)
                    worker.page = page.context.new_page()
                    tabs.callback(worker.page.close)
                    worker.progress = self.progress
                    worker.workers = self.workers
                    self.workers.append(worker)
                for pos in range(0, len(jobs), max(width, 1)):
                    if self.progress["processed"]:
                        self.wait(page, 3600)
                    self.group(jobs[pos : pos + width])
            self.publish("finished" if self.progress["planned"] else "no_candidates")
        except Halt as e:
            self.publish(str(e))
        except Exception as e:
            diag.error(e, "automatic")
            self.publish(
                self.blocked or ("PAGE_LOADING" if temporary(e) else "NETWORK_ERROR")
            )
