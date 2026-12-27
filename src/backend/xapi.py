"""Opt-in read-only X v2 jobs. Never send tokens to logs or persist them."""

import json
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx

from indexer import uid

from . import like_tools, liking_users, parents, period
from . import store as db

PARENTS = ("bridges", "parents")

FIELDS = "author_id,created_at,conversation_id,in_reply_to_user_id,referenced_tweets,public_metrics"
SEARCH = {
    "incoming": f"to:{db.ME} is:reply -from:{db.ME}",
    "new": f"from:{db.ME} -is:retweet",
}
LOOKUP = {
    "missing": "t.likes is null",
    "relations": "(t.parent is null and t.target is not null) or (t.parent is not null and t.target is null)",
    "refresh": "t.created>=date('now','-30 days')",
}


LOOKUP["gaps"] = f"({LOOKUP['missing']}) or ({LOOKUP['relations']})"


def archive(c):
    row = c.execute(
        """select a.k,min(t.created),max(t.created),count(distinct t.i)
      from user_aliases a join tweets t on t.u=a.k join evidence e on e.i=t.i
      where a.handle=? and (e.source like 'tweets%.js' or e.source='tweet.js')
      and exists(select 1 from import_history where lower(source)='account.js')""",
        (db.ME,),
    ).fetchone()
    if not uid(row[0]) or not row[1] or not row[2]:
        return None
    return dict(me=row[0], first=row[1], last=row[2], posts=row[3])


def liked_without_author(c, me, ids=None, start="", end="", count_only=False):
    restriction = ""
    params = [me]
    if start or end:
        restriction = f" and {period.DAY_SQL} between ? and ?"
        params.extend([start, end or "9999-12-31"])
    if ids is not None:
        if not ids:
            return 0 if count_only else []
        restriction += " and t.i in (" + ",".join("?" for _ in ids) + ")"
    query = (
        """ from likes l join tweets t using(i)
        left join collection_progress p on p.mode='xauthors' and p.i=t.i
        where l.b=? and t.u is null and t.conflict=0 and coalesce(t.kind,'')!='unavailable'
        and (p.i is null or julianday(p.at)<julianday('now','-7 days'))
        and length(t.i) between 1 and 19 and t.i glob '[1-9]*' and t.i not glob '*[^0-9]*'"""
        + restriction
    )
    args = (*params, *(ids or []))
    if count_only:
        return c.execute("select count(*)" + query, args).fetchone()[0]
    return [
        i
        for (i,) in c.execute(
            "select t.i" + query + " order by length(t.i) desc,t.i desc", args
        )
    ]


def save_authors(c, me, items, requested):
    # A like already exists. Only enrich its exact post, never infer a like date.
    pending = set(liked_without_author(c, me, requested))
    found = set()
    for item in items:
        i, author = uid(item.get("id")), uid(item.get("author_id"))
        if i not in pending or not author or i in found:
            continue
        db.post(
            c,
            dict(tweet_id=i, author_id=author, created_at=item.get("created_at")),
            "xapi-authors",
        )
        found.add(i)
    for i in pending - found:
        c.execute(
            "insert or replace into collection_progress values('xauthors',?,?,'unavailable',0,null)",
            (i, db.now()),
        )
    return len(found), len(found)


def targets(c, me, mode, start="", end=""):
    condition = "1" if mode == "refresh" and (start or end) else LOOKUP[mode]
    # Avoid retries on unavailable posts and re-reading today's API results.
    return [
        r[0]
        for r in c.execute(
            f"""select t.i from tweets t left join collection_progress p
       on p.mode='xapi' and p.i=t.i where t.u=:me and {period.RANGE_SQL} and coalesce(t.kind,'')!='repost'
       and t.conflict=0 and ({condition}) and (p.i is null or
       (p.state='ok' and date(p.at)<date('now')) or
       (p.state!='ok' and julianday(p.at)<julianday('now','-7 days')))
       order by t.created desc,t.i desc""",
            dict(me=me, start=start, end=end),
        )
        if re.fullmatch("[1-9][0-9]{0,18}", r[0])
    ]


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def search_key(mode, start, end):
    return "xapi_" + mode + (f":{start}:{end}" if start or end else "")


def window(c, a, mode, first="", last=""):
    row = c.execute(
        "select v from settings where k=?", (search_key(mode, first, last),)
    ).fetchone()
    saved = json.loads(row[0]) if row else {}
    if saved.get("next_token"):
        return saved
    start = (
        a["first"][:10] + "T00:00:00Z"
        if mode == "incoming"
        else iso(
            datetime.fromisoformat(a["last"]).astimezone(timezone.utc)
            + timedelta(seconds=1)
        )
    )
    if first:
        start = first + "T00:00:00Z"
    start = max(start, saved.get("end_time", ""))
    until = iso(datetime.now(timezone.utc) - timedelta(minutes=1))
    if last:
        until = min(until, period.next_day(last) + "T00:00:00Z")
    return dict(
        start_time=start,
        end_time=until,
    )


def save_page(c, me, mode, items, requested):
    if mode == "authors":
        return save_authors(c, me, items, requested)
    saved = added = 0
    done = set()
    for item in items:
        i = uid(item.get("id"))
        author = uid(item.get("author_id"))
        if not i or not author or i in done:
            continue
        refs = {
            x.get("type"): uid(x.get("id"))
            for x in item.get("referenced_tweets") or item.get("referenced_posts") or []
        }
        parent = refs.get("replied_to")
        target = uid(item.get("in_reply_to_user_id"))
        if mode in PARENTS:
            if i not in requested or author == me:
                continue
            if not c.execute(
                """select 1 from tweets where u=? and parent=? and conflict=0
                and (target is null or target=? or target like '@%')""",
                (me, i, author),
            ).fetchone():
                continue
            if not parent and target:
                continue
            if not parent and not item.get("conversation_id"):
                continue
        elif mode == "incoming":
            if not parent or author == me:
                continue
            local = c.execute("select u from tweets where i=?", (parent,)).fetchone()
            if target and target != me or local and local[0] and local[0] != me:
                continue
            if target != me and not (local and local[0] == me):
                continue
            target = me
        elif author != me or (mode in LOOKUP and i not in requested):
            continue
        if refs.get("retweeted"):
            continue
        metrics = item.get("public_metrics") or {}
        old = db.post(
            c,
            dict(
                tweet_id=i,
                author_id=author,
                created_at=item.get("created_at"),
                parent_tweet_id=parent,
                target_id=target,
                conversation_id=uid(item.get("conversation_id")),
                quoted_tweet_id=refs.get("quoted"),
                like_count=metrics.get("like_count"),
                reply_count=metrics.get("reply_count"),
                repost_count=metrics.get("retweet_count", metrics.get("repost_count")),
            ),
            "xapi",
        )
        saved += 1
        added += int(not old)
        done.add(i)
    for i in set(requested) | done:
        c.execute(
            "insert or replace into collection_progress values('xapi',?,?,?,0,null)",
            (i, db.now(), "ok" if i in done else "unavailable"),
        )
    return saved, added


class PaidReads:
    def __init__(self, svc):
        self.s = svc
        self.stop = threading.Event()
        self.thread = None
        self.ticket = None
        self.status = {"state": "idle"}

    def busy(self):
        return bool(self.thread and self.thread.is_alive())

    def plan(self, mode, limit, post="", priority=False, start="", end="", skip="off"):
        period.validate(start, end)
        like_tools.rule(skip)
        if (
            mode not in (*LOOKUP, *SEARCH, *PARENTS, "likers", "authors")
            or type(limit) != int
            or not 1 <= limit <= 50000
            or (mode in SEARCH and limit < 10)
        ):
            raise ValueError("请核对模式和条数，搜索最少 10 条，最多 50000 条")
        with self.s.lock:
            if self.busy():
                raise ValueError("已有 API 任务运行中")
            c = self.s.c
            a = archive(c)
            if not a:
                raise ValueError("请先导入本人的 account.js 和 tweets.js")
            ids = targets(c, a["me"], mode, start, end) if mode in LOOKUP else []
            if mode == "authors":
                ids = liked_without_author(c, a["me"], start=start, end=end)
            if mode in PARENTS:
                ids = parents.pending(
                    c, a["me"], mode == "bridges", start=start, end=end
                )
            span = window(c, a, mode, start, end) if mode in SEARCH else {}
            cap = (
                (
                    min(limit, len(ids))
                    if mode in LOOKUP or mode in PARENTS or mode == "authors"
                    else (limit if span["start_time"] < span["end_time"] else 0)
                )
                if mode != "likers"
                else 0
            )
            estimate = None
            queue = {}
            if mode == "likers":
                jobs, queue = liking_users.plan_queue(
                    c, a["me"], post, priority, start, end, skip
                )
                ids = [i for i, n, state in jobs]
                estimate = sum(n or 0 for i, n, state in jobs)
                cap = min(limit, 7500) if jobs else 0
            nonce = secrets.token_urlsafe(24)
            self.ticket = (
                nonce,
                time.monotonic() + 300,
                a["me"],
                mode,
                cap,
                ids[:cap],
                span,
                (post, queue, skip),
                start,
                end,
            )
            return dict(
                ticket=nonce,
                mode=mode,
                archive=a["posts"],
                eligible=len(ids) if mode not in SEARCH else None,
                estimate=estimate,
                **queue,
                cap=cap,
                usd=cap / 100 if mode == "likers" else cap / 200,
                user_usd=cap / 100 if mode == "likers" else None,
                start=span.get("start_time"),
                end=span.get("end_time"),
                resume=bool(span.get("next_token")),
            )

    def start(self, ticket, confirmed, bearer):
        with self.s.lock:
            if (
                self.busy()
                or not self.ticket
                or ticket != self.ticket[0]
                or time.monotonic() > self.ticket[1]
                or not self.ticket[4]
                or confirmed is not True
            ):
                raise ValueError("请重新估算并确认费用")
            if not isinstance(bearer, str) or not re.fullmatch(
                r"[!-~]{10,4096}", bearer
            ):
                raise ValueError("请填写有效的 Bearer Token")
            if db.setting(self.s.c, "task") != "running":
                raise ValueError("请先恢复采集")
            args = self.ticket[2:]
            self.ticket = None
            self.stop.clear()
            self.status = dict(
                state="running",
                mode=args[1],
                start=args[-2],
                end=args[-1],
                cap=args[2],
                read=0,
                saved=0,
                added=0,
                pages=0,
                usd=0,
            )
            if args[1] == "likers":
                post, counts, _ = args[-3]
                self.status.update(
                    **counts,
                    initial_posts=counts["pending_posts"],
                    completed_posts=0,
                    single_post=bool(post),
                )
            self.thread = threading.Thread(
                target=self.run, args=(*args, bearer), daemon=True
            )
            self.thread.start()

    def run(self, me, mode, cap, ids, span, selection, start, end, bearer):
        reserved = None
        unique_users = set()
        st = self.status
        try:
            with httpx.Client(
                base_url="https://api.x.com/2/",
                headers={"Authorization": "Bearer " + bearer},
                timeout=25,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                while True:
                    if self.stop.is_set():
                        st["state"] = "stopped"
                        return
                    left = cap - st["read"]
                    with self.s.lock:
                        if db.setting(self.s.c, "task") != "running":
                            st["state"] = "stopped"
                            return
                        if mode == "likers":
                            if not ids:
                                st["state"] = "finished"
                                return
                            jobs = liking_users.candidates(
                                self.s.c, me, ids[0], start=start, end=end
                            )
                            if not jobs:
                                ids = ids[1:]
                                continue
                            i, expected, state = jobs[0]
                            if reserved != i:
                                if reserved:
                                    self.s.release_likers(reserved)
                                    reserved = None
                                if not self.s.reserve_likers(i):
                                    ids = ids[1:]
                                    continue
                                reserved = i
                            path = f"tweets/{i}/liking_users"
                            params = {
                                "max_results": min(100, left),
                                "user.fields": "id,name,username",
                            }
                            if state and state.startswith("next:"):
                                params["pagination_token"] = state[5:]
                        elif mode in LOOKUP or mode in PARENTS or mode == "authors":
                            if not ids:
                                st["state"] = "finished"
                                return
                            batch = ids[: min(100, left)]
                            ids = ids[len(batch) :]
                            # Recheck missing values if Chrome wrote to the library after preview.
                            if mode == "authors":
                                batch = liked_without_author(
                                    self.s.c, me, batch, start, end
                                )
                            elif mode in PARENTS:
                                remaining = set(
                                    parents.pending(
                                        self.s.c,
                                        me,
                                        mode == "bridges",
                                        start=start,
                                        end=end,
                                    )
                                )
                                batch = [i for i in batch if i in remaining]
                            elif mode != "refresh":
                                batch = [
                                    i
                                    for i in batch
                                    if self.s.c.execute(
                                        f"select 1 from tweets t where i=? and u=? and conflict=0 and ({LOOKUP[mode]})",
                                        (i, me),
                                    ).fetchone()
                                ]
                            if not batch:
                                continue
                            path = "tweets"
                            params = {"ids": ",".join(batch)}
                        else:
                            if left < 10:
                                st["state"] = "limit"
                                return
                            batch = []
                            path = "tweets/search/all"
                            params = dict(
                                query=SEARCH[mode], max_results=min(500, left), **span
                            )
                    if mode != "likers":
                        params["tweet.fields"] = (
                            "author_id,created_at" if mode == "authors" else FIELDS
                        )
                    response = client.get(path, params=params)
                    if mode == "likers":
                        # Only use a faster cadence with explicit quota feedback.
                        for header, key in (
                            ("remaining", "remaining"),
                            ("reset", "reset"),
                        ):
                            value = response.headers.get("x-rate-limit-" + header, "")
                            st[key] = (
                                int(value)
                                if value.isascii()
                                and value.isdecimal()
                                and len(value) <= 10
                                else None
                            )
                        st["delay"] = (
                            0
                            if st["remaining"]
                            and st["reset"]
                            and time.time() < st["reset"] <= time.time() + 901
                            else 12.1
                        )
                    if response.status_code != 200:
                        st.update(state="http", code=response.status_code)
                        return
                    payload = response.json()
                    items = payload.get("data", [])
                    if (
                        not isinstance(items, list)
                        or len(items) > left
                        or (
                            not items
                            and not payload.get("meta")
                            and not payload.get("errors")
                        )
                    ):
                        st["state"] = "invalid"
                        return
                    st["pages"] += 1
                    st["read"] += len(items)
                    if mode != "likers":
                        st["usd"] = st["read"] / 200
                    meta = payload.get("meta") or {}
                    cursor = meta.get("next_token")
                    if mode == "likers":
                        if (
                            payload.get("errors")
                            or not meta
                            or (cursor and cursor == params.get("pagination_token"))
                            or any(not uid(x.get("id")) for x in items)
                        ):
                            st["state"] = "partial"
                            return
                        unique_users.update(uid(x.get("id")) for x in items)
                        st.update(
                            distinct=len(unique_users),
                            usd=len(unique_users) / 100,
                            user_usd=len(unique_users) / 100,
                        )
                        with self.s.lock:
                            with self.s.c:
                                saved, added = liking_users.save(
                                    self.s.c, me, i, items, cursor, expected
                                )
                            self.s.changed()
                        st["saved"] += saved
                        st["added"] += added
                        if not cursor:
                            st["completed_posts"] += 1
                            st["pending_posts"] -= 1
                            ids = ids[1:]
                        was_partial = bool(state and state.startswith("next:"))
                        st["unfinished_posts"] += int(bool(cursor)) - int(was_partial)
                        if state == "done":
                            st["recheck_posts"] -= 1
                        if not ids:
                            st["state"] = "finished"
                            return
                        if st["read"] >= cap or st["pages"] >= 75:
                            st["state"] = "limit"
                            return
                        if st["remaining"] == 0:
                            st["state"] = "rate"
                            return
                        if st["delay"]:
                            self.stop.wait(st["delay"])
                        continue
                    partial = bool(payload.get("errors")) and mode in SEARCH
                    if mode in SEARCH and (
                        not meta or cursor and cursor == span.get("next_token")
                    ):
                        partial = True
                    with self.s.lock:
                        with self.s.c:
                            saved, added = save_page(self.s.c, me, mode, items, batch)
                            if items and not saved:
                                partial = True
                            if mode in SEARCH:
                                key = "reads_" + search_key(mode, start, end)
                                previous = self.s.c.execute(
                                    "select v from settings where k=?", (key,)
                                ).fetchone()
                                totals = (
                                    json.loads(previous[0]) if previous else {"read": 0}
                                )
                                totals["read"] += len(items)
                                self.s.c.execute(
                                    "insert or replace into settings values(?,?)",
                                    (key, json.dumps(totals)),
                                )
                            if mode in SEARCH and not partial:
                                if cursor:
                                    span["next_token"] = cursor
                                else:
                                    span.pop("next_token", None)
                                self.s.c.execute(
                                    "insert or replace into settings values(?,?)",
                                    (search_key(mode, start, end), json.dumps(span)),
                                )
                        self.s.changed()
                    st["saved"] += saved
                    st["added"] += added
                    if partial or (payload.get("errors") and not items):
                        st["state"] = "partial"
                        return
                    if (mode in SEARCH and not cursor) or (
                        mode not in SEARCH and not ids
                    ):
                        st["state"] = "finished"
                        return
                    if st["read"] >= cap or st["pages"] >= 500:
                        st["state"] = "limit"
                        return
                    if response.headers.get("x-rate-limit-remaining") == "0":
                        st["state"] = "rate"
                        return
                    self.stop.wait(3.1 if mode in SEARCH else 1.1)
        except Exception:
            # Never include request headers, payloads, or exceptions in diagnostics.
            st["state"] = "error"
        finally:
            if reserved:
                self.s.release_likers(reserved)
            if mode == "likers":
                # Recount the full preview scope even on stop, HTTP error or a partial last page.
                try:
                    with self.s.lock:
                        _, counts = liking_users.plan_queue(
                            self.s.c, me, selection[0], False, start, end, selection[2]
                        )
                    st.update(counts)
                except Exception:
                    st["recount_failed"] = True

    def snapshot(self):
        with self.s.lock:
            status = self.status.copy()
            if self.busy():
                status["state"] = "running"
            return status
