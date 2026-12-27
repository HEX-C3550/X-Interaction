"""Visible X controls with identity checks and explicit, scoped batch consent."""

import re
import secrets
import time
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as BrowserTimeout

from debug32 import PROBE
from indexer import uid, user

from . import diagnostics as diag
from .store import ME, follow


def target(c, action, key, confirmed):
    if action not in ("unfollow", "removeFollower") or confirmed is not True:
        raise ValueError("请逐个确认账号")
    kind = "following" if action == "unfollow" else "followers"
    row = c.execute(
        """select u.id,u.handle from users u join follows f using(k)
      where k=? and f.kind=? and f.active=1 and k not in
      (select k from user_aliases where handle=?)""",
        (key, kind, ME),
    ).fetchone()
    if not row or not uid(row["id"]) or user(row["handle"]) == ME:
        raise ValueError("缺少可核对的数字 ID 或关系，请先同步资料")
    return dict(
        social=action, key=key, number=row["id"], handle=user(row["handle"]), kind=kind
    )


def state(status):
    diag.state["social"] = status
    diag.log("social." + status)
    return status


def preview(c, keys=None, group=None, action="unfollow"):
    """Resolve the explicit scope once. Never expand a group while processing."""
    if action not in ("unfollow", "removeFollower"):
        raise ValueError("未知操作")
    kind = "following" if action == "unfollow" else "followers"
    if group is not None:
        if keys is not None or not isinstance(group, str) or not group.strip():
            raise ValueError("请选择一个分组")
        keys = [
            r[0]
            for r in c.execute(
                """select u.k from users u join follows f using(k)
            where u.label=? and f.kind=? and f.active=1 order by u.handle,u.k""",
                (group, kind),
            )
        ]
    if not isinstance(keys, list) or any(not isinstance(k, str) or not k for k in keys):
        raise ValueError("请勾选账号")
    rows = []
    skipped = 0
    for key in dict.fromkeys(keys):
        try:
            item = target(c, action, key, True)
        except ValueError:
            skipped += 1
            continue
        row = c.execute(
            """select name,label,exists(select 1 from follows where k=users.k
             and kind=? and active=1) mutual from users where k=?""",
            ("followers" if action == "unfollow" else "following", key),
        ).fetchone()
        rows.append(
            dict(key=key, number=item["number"], handle=item["handle"], **dict(row))
        )
    return dict(rows=rows, skipped=skipped, action=action, today=today(c, kind))


def today(c, kind):
    return c.execute(
        """select count(*) from follow_history where kind=? and active=0
        and source in ('x-confirmed','user-confirmed') and date(at,'localtime')=date('now','localtime')""",
        (kind,),
    ).fetchone()[0]


def issue(svc, result):
    # One short-lived preview per local dashboard. No background retries on restart.
    code = secrets.token_urlsafe(24)
    svc.social_preview = (
        code,
        time.monotonic() + 600,
        result["action"],
        {r["key"]: r for r in result["rows"]},
    )
    return dict(result, ticket=code)


def consume(svc, body):
    ticket = getattr(svc, "social_preview", None)
    if (
        not ticket
        or body.get("ticket") != ticket[0]
        or time.monotonic() > ticket[1]
        or body.get("action") != ticket[2]
    ):
        raise ValueError("预览已变更或过期，请重新核对名单")
    keys = body.get("keys")
    if (
        not isinstance(keys, list)
        or not keys
        or any(not isinstance(k, str) or k not in ticket[3] for k in keys)
    ):
        raise ValueError("只能处理预览中勾选的账号")
    cap = body.get("dailyLimit", 0)
    if type(cap) is not int or not 0 <= cap <= 999999:
        raise ValueError("每日上限必须为 0 至 999999 的整数")
    automatic = body.get("automatic") is True
    if automatic and body.get("acceptedRisk") is not True:
        raise ValueError("请确认自动执行风险")
    opts = review(svc.c, dict(body, items=[ticket[3][k] for k in keys]))
    if automatic and any(not item["handle"] for item in opts["items"]):
        raise ValueError(
            "自动执行需要所有目标都有用户名和数字 ID，请取消勾选资料不全的账号"
        )
    opts.update(
        automatic=automatic,
        dailyLimit=cap,
        background=automatic and body.get("background") is True,
    )
    svc.social_preview = None
    return opts


def review(c, body):
    items = body.get("items")
    if body.get("confirmed") is not True or not isinstance(items, list) or not items:
        raise ValueError("请先预览并确认名单")
    queue = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str):
            raise ValueError("无效的账号")
        opts = target(c, body.get("action", "unfollow"), item["key"], True)
        if not unchanged(c, opts, item):
            raise ValueError("账号或分组已改变，请重新预览")
        queue[opts["number"]] = dict(opts, label=item["label"])
    return dict(
        social="review",
        action=body.get("action", "unfollow"),
        items=list(queue.values()),
    )


def unchanged(c, opts, item):
    return all(
        opts[field] == item.get(field) for field in ("number", "handle")
    ) and bool(
        c.execute(
            "select 1 from users where k=? and label=?",
            (opts["key"], item.get("label")),
        ).fetchone()
    )


def progress(total, confirmed=0, skipped=0, phase="active", action="unfollow"):
    diag.state["unfollowReview"] = dict(
        total=total, confirmed=confirmed, skipped=skipped, phase=phase, action=action
    )


def minimize(page):
    session = page.context.new_cdp_session(page)
    try:
        window = session.send("Browser.getWindowForTarget")
        session.send(
            "Browser.setWindowBounds",
            {"windowId": window["windowId"], "bounds": {"windowState": "minimized"}},
        )
    finally:
        session.detach()


def run_review(ctx, opts, svc, stop):
    total = len(opts["items"])
    confirmed = skipped = 0
    phase = "interrupted"
    action = opts["action"]
    cap = opts.get("dailyLimit", 0)
    try:
        for item in opts["items"]:
            if stop.is_set():
                phase = "stopped"
                return
            with svc.lock:
                if cap and today(svc.c, item["kind"]) >= cap:
                    phase = "limit"
                    return
                try:
                    check = target(svc.c, action, item["key"], True)
                except ValueError:
                    check = None
                valid = check and unchanged(svc.c, check, item)
            if not valid:
                skipped += 1
                progress(total, confirmed, skipped, action=action)
                continue
            page = ctx.new_page()
            try:
                if opts.get("background"):
                    minimize(page)
                blocked = []

                def check_response(res):
                    if urlparse(res.url).hostname in (
                        "x.com",
                        "api.x.com",
                    ) and res.status in (401, 403, 429):
                        blocked.append(res.status)

                page.on("response", check_response)
                result = prepare(
                    page,
                    dict(item, automatic=opts.get("automatic", False), blocked=blocked),
                    svc,
                    stop,
                )
            finally:
                if not page.is_closed():
                    page.close()
            if result == "confirmed":
                confirmed += 1
            if blocked:
                state("restricted")
                return
            if stop.is_set():
                phase = "stopped"
                return
            elif result in ("cancelled", "not_follower", "not_following"):
                skipped += 1
            elif result != "confirmed":
                return
            progress(total, confirmed, skipped, action=action)
        phase = "finished"
    finally:
        progress(total, confirmed, skipped, phase, action)


def account_status(page):
    url = urlparse(page.url)
    if url.hostname != "x.com" or url.scheme != "https":
        return "profile_route"
    snap = page.evaluate(PROBE)
    if snap["challenge"] or snap["login"]:
        return "profile_login"
    if {h for _, h in snap["evidence"]} != {ME}:
        return "profile_owner"
    return ""


def profile_status(page, number, expected="", relations=None):
    if issue := account_status(page):
        return issue
    url = urlparse(page.url)
    path = url.path.rstrip("/").lower()
    if not re.fullmatch(r"/[a-z0-9_]{1,15}", path) or path == "/" + ME:
        return "profile_route"
    if expected and path != "/" + expected:
        return "profile_changed"
    result = page.evaluate(
        r"""([number,path])=>{
     if(location.origin!=='https://x.com'||location.pathname.toLowerCase().replace(/\/$/,'')!==path)return 'profile_route'
     const root=document.querySelector('[data-testid=primaryColumn]')||document.querySelector('main,[role=main]')
     if(!root)return 'profile_loading'
     const outside=e=>e.getClientRects().length && !e.closest('article,[role=article],aside,[data-testid=UserCell],[data-testid=sidebarColumn],[role=dialog],[data-testid=tweet]')
     const inHeader=e=>{
       const cell=e.closest('[data-testid=cellInnerDiv]')
       return !cell || [...cell.querySelectorAll('[data-testid=userActions],[data-testid^=UserAvatar-Container-]')].some(outside)
     }
     const handle=path.slice(1)
     const names=[...root.querySelectorAll('[data-testid="UserName"],[data-testid="User-Name"]')].filter(e=>outside(e)&&inHeader(e))
     const headers=names.filter(e=>[e,...e.querySelectorAll('span')].some(s=>
       outside(s)&&s.innerText.toLowerCase().replace(/[\u200b-\u200f\u2066-\u2069]/g,'').split(/\s+/).includes('@'+handle)))
     const exact=e=>e.innerText?.trim().toLowerCase().replace(/[\u200b-\u200f\u2066-\u2069]/g,'')==='@'+handle
     // Some profile layouts omit every test id. Only use the exact visible
     // handle above the timeline, backed by a matching rendered user object.
     const firstPost=root.querySelector('article,[role=article],[data-testid=tweet]')
     const beforePosts=e=>!firstPost || (e.compareDocumentPosition(firstPost)&4)
     const plain=[...root.querySelectorAll('span')].filter(e=>beforePosts(e)&&outside(e)&&exact(e))
     if(!headers.length&&!plain.length)return 'profile_name'
     let following=null,fan=null,linked=false
     const badges=[...root.querySelectorAll('span,[data-testid=userFollowIndicator]')].filter(e=>beforePosts(e)&&outside(e))
     if(badges.some(e=>/^(关注了你|关注你|跟隨你|Follows you)$/i.test(e.innerText.trim())))fan=true
     const ids=new Set()
     for(const e of root.querySelectorAll('[data-testid]')){
       const m=e.dataset.testid.match(/^([1-9]\d{0,21})-(?:follow|unfollow|usercard)$/)
       if(m&&outside(e)&&inHeader(e)){
         ids.add(m[1])
         if(m[1]===number&&/-(?:un)?follow$/.test(e.dataset.testid))following=e.dataset.testid.endsWith('-unfollow')
       }
     }
     // Public identity attached to the rendered header, never a timeline or recommendation.
     for(const header of [...headers,...plain]){
       const key=Object.keys(header).find(k=>k.startsWith('__reactFiber'))
       let node=key&&header[key]
       for(let n=0;node&&n<16;n++,node=node.return){
         const u=node.memoizedProps?.user
         if(u?.core?.screen_name?.toLowerCase()===handle &&
            typeof u.rest_id==='string' && /^[1-9]\d{0,21}$/.test(u.rest_id)){
           ids.add(u.rest_id)
           linked=true
           if(typeof u.is_following==='boolean')following=u.is_following
           if(typeof u.followed_by==='boolean')fan=u.followed_by
         }
       }
     }
     if(!ids.size||(!headers.length&&!linked))return 'profile_id'
     return ids.size===1&&ids.has(number)?{following,fan}:'profile_conflict'
    }""",
        [number, path],
    )
    if isinstance(result, dict):
        if relations is not None:
            relations.update(result)
        return "verified"
    return result


def verified(page, number):
    return profile_status(page, number) == "verified"


def wait_control(control, timeout=6000):
    try:
        control.first.wait_for(state="visible", timeout=timeout)
    except BrowserTimeout:
        return False
    return control.count() == 1 and control.is_visible()


def matches_dialog(confirm, action, handle):
    if not handle or confirm.count() != 1:
        return False
    dialog = confirm.locator(
        "xpath=ancestor::*[@role='dialog' or @role='alertdialog' or @data-testid='confirmationSheetDialog'][1]"
    )
    if dialog.count() != 1 or not dialog.is_visible():
        return False
    names = set(
        re.findall(r"@([a-z0-9_]{1,15})(?![a-z0-9_])", dialog.inner_text().lower())
    )
    allowed = {
        "unfollow": {"unfollow", "取消关注", "取消關注", "取消跟隨", "entfolgen"},
        "removeFollower": {
            "remove",
            "移除",
            "移除关注者",
            "移除粉丝",
            "移除跟隨者",
            "entfernen",
        },
    }
    return names == {handle} and confirm.inner_text().strip().lower() in allowed[action]


def removal_success(message, handle):
    mentions = set(re.findall(r"@([a-z0-9_]{1,15})(?![a-z0-9_])", message.lower()))
    if mentions and mentions != {handle}:
        return False
    if re.search(
        r"无法|未能|未移除|失败|失敗|couldn.t|failed|not removed|unable", message, re.I
    ):
        return False
    return bool(
        re.search(
            r"已.{0,55}(?:关注者|粉丝|跟隨者|追蹤者).{0,15}(?:移除|移出)|已移除.{0,40}(?:关注者|粉丝|跟隨者|追蹤者)|removed.{0,50}(?:from|as).{0,25}follower",
            message,
            re.I,
        )
    )


def recheck_profile(page, opts, done, path, menu, button, option):
    """Re-read the signed-in profile after a confirmed click. Never resubmit."""
    if done.is_set() or opts.get("blocked") or page.is_closed():
        return False
    state("rechecking")
    try:
        response = page.reload(wait_until="domcontentloaded", timeout=20000)
        if response and response.status >= 400:
            return False

        def snapshot():
            if done.is_set() or opts.get("blocked") or page.is_closed():
                return None
            data = {}
            if profile_status(page, opts["number"], path, data) == "verified":
                return data
            return None

        for _ in range(24):
            page.wait_for_timeout(500)
            if done.is_set() or opts.get("blocked"):
                return False
            data = snapshot()
            if data is not None:
                break
        else:
            return False
        if opts["social"] == "unfollow":
            return data["following"] is False
        if data["fan"] is not None:
            return data["fan"] is False
        if len(menu) < 5 or not wait_control(button) or not snapshot():
            return False
        # Compare the same native menu before and after the submission.
        # Require a full, stable menu. A missing button alone is not evidence.
        items = page.get_by_role("menuitem")
        if items.count():
            return False
        button.click(timeout=3500)
        items.first.wait_for(state="visible", timeout=6500)
        previous = None
        for _ in range(8):
            page.wait_for_timeout(500)
            current = set(items.all_inner_texts())
            data = snapshot()
            if data is None or data["fan"] is True or option.count():
                return False
            if current == previous and len(current & menu) >= max(4, len(menu) - 2):
                return True
            previous = current
    except BrowserTimeout:
        return False
    return False


def save_change(svc, opts):
    with svc.lock:
        with svc.c:
            follow(svc.c, opts["kind"], opts["key"], 0, "x-confirmed")
        svc.changed()
    return state("confirmed")


def prepare(page, opts, svc, done):
    if done.is_set():
        return state("cancelled")
    number = opts["number"]
    state("opening")
    if not opts.get("automatic"):
        page.bring_to_front()
    menu = set()
    option = None
    handle = user(opts.get("handle"))
    try:
        res = page.goto(
            "https://x.com/" + (handle or "i/user/" + number),
            wait_until="domcontentloaded",
            timeout=30000,
        )
    except BrowserTimeout:
        return state("profile_loading")
    if res and res.status >= 400:
        return state("unavailable")
    unfollow = opts["social"] == "unfollow"
    relations = {}
    for _ in range(30):
        if done.is_set():
            return state("cancelled")
        page.wait_for_timeout(500)
        if opts.get("blocked"):
            return state("restricted")
        status = profile_status(page, number, handle, relations)
        if status == "verified":
            break
        if status in ("profile_login", "profile_conflict"):
            return state(status)
    if status != "verified":
        return state(status)
    if unfollow and relations["following"] is False:
        return state("not_following")
    if not unfollow and relations["fan"] is False:
        return state("not_follower")
    path = urlparse(page.url).path.strip("/").lower()
    if opts["handle"] and path != opts["handle"]:
        return state("profile_changed")
    root = page.locator("[data-testid=primaryColumn]").first
    if not root.count():
        root = page.locator("main,[role=main]").first
    visible = ":visible:not(article *,[role=article] *,[data-testid=UserCell] *,aside *,[data-testid=tweet] *)"
    if unfollow:
        button = root.locator(f'[data-testid="{number}-unfollow"]' + visible)
        if not button.count():
            button = root.locator("button[aria-haspopup=dialog]" + visible).and_(
                root.get_by_role(
                    "button",
                    name=re.compile(
                        rf"^(?:取消关注|Unfollow)\s*@{re.escape(path)}$", re.I
                    ),
                )
            )
    else:
        button = root.locator("[data-testid=userActions]" + visible)
        if not button.count():
            button = root.locator("button[aria-haspopup=menu]" + visible).and_(
                root.get_by_role("button", name=re.compile(r"^(更多|More|Mehr)$", re.I))
            )
    if not wait_control(button):
        return state("profile_button")
    if unfollow:
        try:
            button.hover(timeout=3500)
        except BrowserTimeout:
            return state("profile_obscured")

    def same_target():
        return profile_status(page, number, path) == "verified"

    if button.count() != 1 or done.is_set() or not same_target() or opts.get("blocked"):
        return state("manual")
    if not unfollow and page.get_by_role("menuitem").count():
        return state("remove_menu")
    try:
        button.click(timeout=3500)
    except BrowserTimeout:
        return state("profile_obscured")
    if not unfollow:
        option = page.get_by_role(
            "menuitem",
            name=re.compile(
                r"^(Remove this follower|移除(?:此|这位|这个|該|這位|這個|该|这名)?(?:关注者|粉丝|跟隨者|跟随者|追蹤者)|从关注者中移除|Diesen Follower entfernen)$",
                re.I,
            ),
        )
        if not wait_control(option):
            return state("remove_menu")
        menu = set(page.get_by_role("menuitem").all_inner_texts())
        if done.is_set() or opts.get("blocked") or not same_target():
            return state("mismatch")
        try:
            option.click(timeout=3500)
        except BrowserTimeout:
            return state("profile_obscured")
    dialog_buttons = page.locator("[role=dialog], [role=alertdialog]").get_by_role(
        "button",
        name=re.compile(
            r"^(取消关注|取消關注|取消跟隨|Unfollow|Entfolgen)$"
            if unfollow
            else r"^(移除|移除关注者|移除粉丝|移除跟隨者|Remove|Entfernen)$",
            re.I,
        ),
    )
    confirm = page.locator("[data-testid=confirmationSheetConfirm]:visible").or_(
        dialog_buttons
    )
    if not wait_control(confirm):
        return state("confirm_missing")
    toasts = page.locator(
        ":is([data-testid=toast],[role=status],[role=alert],[aria-live=polite]):visible"
    )
    previous = set(toasts.all_inner_texts()) if not unfollow else set()
    # Single-account actions and manual queues always wait for a native user click.
    confirm.evaluate("""el=>{window.__xLocalConfirmed=false;el.addEventListener('click',e=>{
      if(e.isTrusted)window.__xLocalConfirmed=true
    },{once:true})}""")
    if opts.get("automatic"):
        if (
            done.is_set()
            or not same_target()
            or not matches_dialog(confirm, opts["social"], opts["handle"])
        ):
            return state("mismatch")
        with svc.lock:
            current = target(svc.c, opts["social"], opts["key"], True)
            if not unchanged(svc.c, current, opts):
                return state("mismatch")
        if done.is_set() or opts.get("blocked"):
            return state("cancelled")
        state("applying")
        confirm.click(timeout=3500)
    else:
        state("waiting")
    for _ in range(120):
        if done.is_set() or page.is_closed():
            return state("unverified" if opts.get("automatic") else "cancelled")
        page.wait_for_timeout(500)
        if confirm.is_visible():
            continue
        if not page.evaluate("()=>window.__xLocalConfirmed===true"):
            return state("unverified" if opts.get("automatic") else "cancelled")
        for _ in range(10):
            page.wait_for_timeout(500)
            if opts.get("blocked") or done.is_set():
                return state("unverified")
            latest = {}
            if profile_status(page, number, path, latest) != "verified":
                continue
            if unfollow:
                ok = latest["following"] is False
            else:
                ok = latest["fan"] is False or any(
                    removal_success(message, path)
                    for message in set(toasts.all_inner_texts()) - previous
                )
            if ok:
                return save_change(svc, opts)
        if recheck_profile(page, opts, done, path, menu, button, option):
            return save_change(svc, opts)
        return state("unverified")
    return state("timeout")
