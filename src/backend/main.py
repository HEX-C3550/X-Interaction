import asyncio
import json
import math
import os
import secrets
from base64 import b64decode
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from session import acquire

from . import coverage, fresh, like_tools, roster, social, task_progress
from . import diagnostics as diag
from . import store as db
from .analytics import WEIGHTS
from .auto import options
from .conversations import conversations
from .monitor import Monitor
from .service import ACCOUNT_FIELDS, Service, removal_candidate, select
from .xapi import PaidReads

HOST = "127.0.0.1:8765"
FRONT = db.ROOT / "frontend"


def token():
    path = db.DATA / "pair.key"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(32), "ascii")
    key = path.read_text("ascii").strip()
    if not key:
        raise ValueError("配对码文件为空，请停止服务并移走空文件后重新配对")
    return key


async def pulse(s):
    while True:
        await asyncio.to_thread(roster.schedule, s, monitor)
        await asyncio.to_thread(s.status)
        await asyncio.sleep(4)


@asynccontextmanager
async def lifespan(app):
    global s, monitor, secret, paid
    db.DATA.mkdir(parents=True, exist_ok=True)
    with acquire(db.DATA / "server.lock"):
        s = Service()
        secret = token()
        monitor = Monitor(s)
        paid = PaidReads(s)
        diag.state["backend_running"] = True
        diag.log("backend.started")
        diag.write("performance.json", {"startup": db.now()})
        for name in ["errors.jsonl", "live.jsonl"]:
            (diag.DEBUG / name).touch()
        task = asyncio.create_task(pulse(s))
        try:
            yield
        finally:
            task.cancel()
            paid.stop.set()
            if paid.thread:
                paid.thread.join()
            monitor.stop()
            with s.lock:
                s.c.close()
                diag.state.update(
                    backend_running=False,
                    database_connected=False,
                    extension_connected=False,
                )
                diag.write("status.json", diag.state)
                diag.log("backend.stopped")


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def secure(req: Request, call_next):
    h = req.headers
    if h.get("host") != HOST:
        return Response(status_code=403)
    sync = req.url.path == "/sync"
    if sync:
        if h.get("x-owner") != db.ME or not secrets.compare_digest(h.get("x-pair", "").encode(), secret.encode()):
            return Response(status_code=403)
    elif (
        h.get("origin", "http://" + HOST) != "http://" + HOST
        or (
            req.url.path.startswith("/api/")
            and h.get("sec-fetch-site", "none") not in ("none", "same-origin")
        )
        or (req.method == "POST" and h.get("x-local") != "1")
    ):
        return Response(status_code=403)
    try:
        res = await call_next(req)
    except Exception as e:
        diag.error(e, "sync" if sync else "api")
        return Response(status_code=500)
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    )
    res.headers["Cache-Control"] = "no-store"
    res.headers["X-Content-Type-Options"] = "nosniff"
    return res


@app.post("/sync")
def sync(body: dict):
    with s.lock:
        result = s.sync(body)
        if body.get("claimFresh") is True and result["task"] == "running":
            result["fresh"] = fresh.claim(s.c, s.reserve_likers)
        return result


@app.get("/api/live")
async def live(request: Request):
    async def feed():
        prev = None
        while not await request.is_disconnected():
            stamp = (
                max(f.stat().st_mtime for f in FRONT.iterdir() if f.is_file())
                if os.getenv("X5_DEV")
                else 0
            )
            data = json.dumps(
                dict(
                    diag.state,
                    stamp=stamp,
                    clock=db.now()[:10],
                    seq=diag.recent[-1]["time"] if diag.recent else "",
                )
            )
            if prev != data:
                yield "data: " + data + "\n\n"
                prev = data
            else:
                yield ": pulse\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(feed(), media_type="text/event-stream")


@app.get("/api/debug")
def debug():
    with s.lock, diag.lock:
        return dict(
            logs=list(diag.recent)[::-1],
            stats=[
                dict(
                    r,
                    reason={
                        "time": "无独立时间元素",
                        "permalink": "时间链接未匹配帖子 ID",
                        "profile": "未见站内账号链接",
                        "article": "非 article 卡片",
                        "testid": "无 tweet 标记",
                        "role": "无 article 角色",
                        "container": "名单容器未确认",
                        "aria": "无互动计数标签",
                        "text": "未确认直接回复对象",
                    }.get(r["strategy"])
                    if r["failed"]
                    else "",
                )
                for r in s.c.execute(
                    "select *,round(100.0*ok/(ok+failed),1) rate from parser_stats"
                )
            ],
        )


@app.get("/api/settings")
def config():
    with s.lock:
        return dict(
            token=secret,
            groups=db.groups(s.c),
            weights=WEIGHTS | json.loads(db.setting(s.c, "weights")),
            backups=sorted(
                [p.name for p in (s.folder / "backups").glob("v5-*.sqlite")],
                reverse=True,
            ),
            history=[
                dict(r)
                for r in s.c.execute(
                    "select source,at,report from import_history where lower(source) like '%.js' order by at desc limit 30"
                )
            ],
        )


@app.get("/api/avatar")
def avatar(k: str):
    with s.lock:
        r = s.c.execute("select image from user_avatars where k=?", (k,)).fetchone()
        if not r:
            return Response(status_code=404)
        head, body = r[0].split(",", 1)
        return Response(b64decode(body), media_type=head[5:].split(";")[0])


@app.get("/api/table")
def table(
    view: str = "rank",
    relation: str = "all",
    account_filters: str = "",
    fan_state: str = "all",
    following_state: str = "all",
    start: str = "",
    end: str = "",
    partial: bool = False,
    q: str = "",
    fan: bool = False,
    group: str = "",
    minimum: int = 1,
    maximum: int = 999999,
    roots: int = 0,
    run: int = 0,
    focus: float = 0,
    sort: str = "",
    desc: bool = True,
    offset: int = 0,
    limit: int = 40,
    direction: str = "",
    starter: str = "",
    pending: str = "",
    min_rounds: int = 1,
):
    with s.lock:
        if view == "conversations":
            if (
                starter not in ("", "me", "other", "unknown")
                or pending not in ("", "me", "other")
                or min_rounds < 0
            ):
                raise HTTPException(400, "无效的对话筛选条件")
            return conversations(
                s.report("", "", False),
                q=q,
                fan=fan,
                group=group,
                start=start,
                end=end,
                starter=starter,
                pending=pending,
                min_rounds=min_rounds,
                sort=sort,
                desc=desc,
                offset=offset,
                limit=limit,
            )
        if view == "predictions":
            owner = s.c.execute(
                "select k from user_aliases where handle=?", (db.ME,)
            ).fetchone()
            return like_tools.suggestions(
                s.c,
                owner[0] if owner else "@" + db.ME,
                start,
                end,
                q,
                fan,
                group,
                offset,
                limit,
                sort,
                desc,
            )
        if view in ("givenLikes", "receivedLikes", "likedPosts"):
            return like_list(
                s.c, view, start, end, q, fan, group, sort, desc, offset, limit
            )
        a = s.report(start, end, partial)
        choices = None
        if view in ("rank", "fans") and account_filters:
            try:
                raw = json.loads(account_filters)
                if not isinstance(raw, dict) or any(
                    key not in ACCOUNT_FIELDS
                    or not isinstance(values, list)
                    or not all(isinstance(v, str) for v in values)
                    for key, values in raw.items()
                ):
                    raise ValueError
                choices = {k: set(v) for k, v in raw.items()}
            except ValueError:
                raise HTTPException(400, "无效的账号筛选") from None
        if view == "fans" or choices is not None:
            ranks = a["rank"]
            filters = {}
        if view == "fans":
            changes = {}
            for key, kind, active, at in s.c.execute(
                """with ordered as (
                    select *, lag(active) over(partition by k, kind order by at, rowid) as previous
                    from follow_history
                )
                select k,kind,active,at from ordered
                where source in ('roster','roster-complete','x-confirmed','user-confirmed','extension','playwright')
                and active is not previous and julianday(at)>=julianday('now','-7 days')
                order by at desc"""
            ):
                change = (
                    ("新增粉丝" if active else "粉丝离开")
                    if kind == "followers"
                    else ("新增关注" if active else "不再关注")
                )
                changes.setdefault(key, []).append(change + " " + at[:10])
            if relation == "recent":
                ranks = [
                    r | {"recent": "、".join(changes.get(r["k"], []))} for r in ranks
                ]
            removed = {
                row[0]
                for row in s.c.execute(
                    "select distinct k from follow_history where source in ('x-confirmed','user-confirmed') and kind='followers' and active=0"
                )
            }
            filters = {
                "all": lambda x: (
                    x["fan"] is not None
                    or x["following"] is not None
                    or x["group"] != "未分类"
                ),
                "removed": lambda x: x["k"] in removed or x["group"] == "已移除粉丝",
                "remove": removal_candidate,
                "recent": lambda x: x["k"] in changes,
                "followers": lambda x: x["fan"] == 1,
                "following": lambda x: x["following"] == 1,
                "mutual": lambda x: x["fan"] == 1 and x["following"] == 1,
                "ungrouped": lambda x: (
                    x["group"] == "未分类" and (x["fan"] == 1 or x["following"] == 1)
                ),
                "unnamed": lambda x: (
                    not x["name"] and (x["fan"] == 1 or x["following"] == 1)
                ),
                "past": lambda x: x["fan"] == 0 or x["following"] == 0,
            }
            totals = {k: sum(bool(fn(x)) for x in ranks) for k, fn in filters.items()}
        if view == "fans" or choices is not None:
            # Evaluate historical scopes before inferring absence from a full list.
            last = roster.get(s.c, "last", {})
            states = {"yes": 1, "no": 0, "unknown": None}
            requested = {"fan": fan_state, "following": following_state}
            if any(v != "all" and v not in states for v in requested.values()):
                raise HTTPException(400, "无效的关系筛选")
            matched = []
            for row in ranks:
                if relation in filters and not filters[relation](row):
                    continue
                if (
                    view == "fans"
                    and row["fan"] is None
                    and row["following"] is None
                    and row["group"] == "未分类"
                ):
                    continue
                item = row.copy()
                if str(row["k"]).isdigit():
                    for field, kind in (
                        ("fan", "followers"),
                        ("following", "following"),
                    ):
                        if item[field] is None and last.get(kind + "Full"):
                            item[field] = 0
                if all(
                    value == "all" or item[field] == states[value]
                    for field, value in requested.items()
                ):
                    matched.append(item)
            a = a | dict(rank=matched)
        if direction not in ("", "out", "in", "both"):
            raise HTTPException(400, "无效的互动方向")
        result = select(
            a,
            view,
            q,
            fan,
            group,
            minimum,
            maximum,
            roots,
            run,
            focus,
            sort,
            desc,
            offset,
            limit,
            choices,
            direction,
        )
        keys = {
            r.get(key) for r in result["rows"] for key in ("k", "u", "target", "owner")
        }
        avatars = {r[0] for r in s.c.execute("select k from user_avatars")}
        if view == "network":
            keys.add(a["me"])
        if view == "fans":
            result["totals"] = totals
        result.update(
            users={
                k: dict(a["users"][k], cached=k in avatars)
                for k in keys
                if k in a["users"]
            },
            coverage=a["coverage"],
            placeholders=a["placeholders"],
            me=a["me"],
            events=len(a["events"]),
            posts=len(a["posts"]),
            pairs=len(a["pairs"]),
        )
        return Response(
            json.dumps(result, ensure_ascii=False), media_type="application/json"
        )


def like_list(c, view, start, end, q, fan, group, sort, desc, offset, limit):
    ident = c.execute("select k from user_aliases where handle=?", (db.ME,)).fetchone()
    me = ident[0] if ident else "@" + db.ME
    outgoing = view == "givenLikes"
    other = "t.u" if outgoing else "l.b"
    clauses = ["l.b=:me" if outgoing else "t.u=:me and l.b<>:me"]
    when = "t.created" if view == "likedPosts" else "coalesce(l.at,t.created)"
    if outgoing:
        when = "coalesce(l.at,case when l.source='my-like' then l.observed else t.created end)"
    if start:
        clauses.append(f"substr({when},1,10)>=:start")
    if end:
        clauses.append(f"substr({when},1,10)<=:end")
    if fan:
        clauses.append("u.k in (select k from followers)")
    if group:
        clauses.append("u.label=:grp")
    if q:
        clauses.append(
            "(instr(lower(u.handle),:q) or instr(lower(u.name),:q) or instr(u.id,:q) or instr(t.i,:q))"
        )
    args = dict(
        me=me,
        start=start,
        end=end,
        grp=group,
        q=q.lower().lstrip("@"),
        cap=limit or -1,
        offset=offset,
    )
    sql = (
        f" from likes l join tweets t using(i) left join users u on u.k={other} where "
        + " and ".join(clauses)
    )
    if view == "likedPosts":
        clauses[0] = "t.u=:me"
        if fan or group:
            clauses.append("l.b is not null")
        sql = (
            f" from tweets t {coverage.JOINS} left join likes l on l.i=t.i and l.b<>:me left join users u on u.k=l.b where "
            + " and ".join(clauses)
        )
        return liked_posts(c, sql, args, sort, desc)
    total, known = c.execute("select count(*),count(u.k)" + sql, args).fetchone()
    order = dict(
        i="t.i",
        observed="l.observed",
        k="u.k",
        name="u.name",
        at="l.at",
        created="t.created",
        source="l.source",
    ).get(sort, "l.observed" if outgoing else "t.i")
    items = c.execute(
        """select l.i,u.k,u.handle,u.name,u.id,l.at,l.observed,t.created,l.source,
       case when t.conflict then '冲突待核' when u.k is null then '作者未知' when u.k=:me then '本人' else '已识别' end status"""
        + sql
        + " order by "
        + order
        + (" desc" if desc else " asc")
        + (",l.rowid desc" if desc else ",l.rowid asc")
        + " limit :cap offset :offset",
        args,
    )
    rows = [dict(x) for x in items]
    users = {
        r["k"]: {key: r[key] for key in ("handle", "id", "name")}
        for r in rows
        if r["k"]
    }
    for (key,) in c.execute("select k from user_avatars"):
        if key in users:
            users[key]["cached"] = True
    return Response(
        json.dumps(
            dict(total=total, known=known, rows=rows, users=users, me=me),
            ensure_ascii=False,
        ),
        media_type="application/json",
    )


def liked_posts(c, sql, args, sort, desc):
    total, records, people = c.execute(
        "select count(distinct t.i),count(l.b),count(distinct l.b)" + sql, args
    ).fetchone()
    order = {
        "knownLikes": "count(l.b)",
        "likes": "t.likes",
        "i": "length(t.i)",
        "created": "t.created",
    }.get(sort, "t.created")
    query = (
        f"""select t.i,t.created,t.likes,count(l.b) knownLikes,{coverage.DONE} listComplete,
       case when t.conflict then '冲突待核' when t.kind='repost' then '转帖'
       when t.kind='reply' or t.parent is not null or t.target is not null then '评论'
       when t.kind='quote' then '引用' when t.root then '主帖' else '待确认' end type,
       json_group_array(l.b) filter(where l.b is not null) members,
       instr(coalesce(t.missing,''),'POST_ID')>0 inferredTime,
       (select count(*) from likes known where known.i=t.i) captured"""
        + sql
        + " group by t.i order by "
        + order
        + (" desc" if desc else " asc")
        + ",t.i desc limit :cap offset :offset"
    )
    rows = [dict(r) for r in c.execute(query, args)]
    for r in rows:
        r["members"] = json.loads(r["members"])
    keys = {k for r in rows for k in r["members"]}
    users = {
        r["k"]: dict(r)
        for r in c.execute("""select u.k,u.name,u.handle,u.id,a.k is not null cached
        from users u left join user_avatars a using(k)""")
        if r["k"] in keys
    }
    for r in rows:
        r["members"].sort(key=lambda k: users[k]["handle"] or k)
        r["url"] = "https://x.com/i/status/" + r["i"]
    return dict(
        total=total,
        records=records,
        people=people,
        rows=rows,
        users=users,
        me=args["me"],
    )


@app.get("/api/detail")
def detail(
    k: str = "",
    i: str = "",
    target: str = "",
    start: str = "",
    end: str = "",
    partial: bool = False,
):
    with s.lock:
        a = s.report(start, end, partial)
        ev = [
            e
            for e in a["events"]
            if (not k or e["k"] == k)
            and (not i or i in (e["i"], e["parent"], e["root"]))
            and (
                not target
                or e["target"] == target
                and (
                    e["action"] == "outside"
                    and (partial or e["status"] == "CONFIRMED")
                    or e["action"] == "partial"
                    and partial
                )
            )
        ]
        history = [
            dict(r)
            for r in s.c.execute(
                "select * from follow_history where k=? order by at desc", (k,)
            )
        ]
        evidence = [
            dict(r) for r in s.c.execute("select * from evidence where i=?", (i,))
        ]
        likes = [dict(r) for r in s.c.execute("select * from likes where i=?", (i,))]
        related = {e[field] for e in ev for field in ("k", "target", "owner")}
        replies = []
        if i:
            replies = [
                {field: post[field] for field in ("i", "u", "created", "status")}
                for post in a["posts"]
                if post["parent"] == i
                and post["reply"]
                and post["status"] not in ("CONFLICT", "UNAVAILABLE")
            ]
            related.update(row["u"] for row in replies)
            related.update(row["b"] for row in likes)
        aliases = [
            row[0]
            for row in s.c.execute("select handle from user_aliases where k=?", (k,))
        ]
        return dict(
            events=ev,
            history=history,
            evidence=evidence,
            likes=likes,
            directReplies=replies,
            aliases=aliases,
            users={key: a["users"][key] for key in related if key in a["users"]},
        )


@app.get("/api/collection-progress")
def progress_table(kind: str, start: str = "", end: str = "", skip: str = "off"):
    try:
        return task_progress.snapshot(s.folder, kind, start, end, skip)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.get("/api/x/status")
def x_status():
    return paid.snapshot()


@app.post("/api/x/plan")
def x_plan(body: dict):
    try:
        return paid.plan(
            body.get("mode", "gaps"),
            body.get("limit", 200),
            body.get("post", ""),
            body.get("priority"),
            body.get("start", ""),
            body.get("end", ""),
            body.get("skip", "off"),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/x/run")
def x_run(body: dict):
    try:
        paid.start(
            body.get("ticket"),
            body.get("confirmed"),
            body.get("token"),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return x_status()


@app.post("/api/x/stop")
def x_stop():
    paid.stop.set()
    return "已请求在当前页后停止"


@app.post("/api/action")
def action(body: dict):
    op = body.get("op")
    if op in ("pauseRoster", "pauseAutomatic"):
        kind = "roster" if op == "pauseRoster" else "automatic"
        if not monitor.pause_job(kind):
            return "当前没有对应的任务"
        return "已请求暂停本次任务，扩展采集状态不变"
    if op == "stopUnfollowReview":
        monitor.review_stop.set()
        return "已请求停止。已在 X 确认的操作不会撤销。"
    if op in ("previewUnfollow", "reviewUnfollow"):
        with s.lock:
            try:
                if op == "previewUnfollow":
                    return social.issue(
                        s,
                        social.preview(
                            s.c,
                            body.get("keys"),
                            body.get("group"),
                            body.get("action", "unfollow"),
                        ),
                    )
                opts = social.consume(s, body)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
        if not monitor.start(opts):
            raise HTTPException(409, "已有任务运行中，请等待任务结束")
        return (
            "已启动本次勾选名单，结果以 X 实际关系为准。"
            if opts["automatic"]
            else "已开始逐个复核，请在专用 Chrome 确认或取消。"
        )
    if op == "social":
        with s.lock:
            try:
                opts = social.target(
                    s.c, body.get("action"), body.get("key"), body.get("confirmed")
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
        if not monitor.start(opts):
            raise HTTPException(409, "请等待当前任务结束")
        return "请在专用 Chrome 中核对账号并完成 X 的最终确认"
    if op == "roster":
        if not roster.schedule(s, monitor, True):
            raise HTTPException(409, "请先恢复采集或等待其他任务结束")
        return "已安排自动同步"
    if op == "rosterDaily":
        with s.lock, s.c:
            roster.put(s.c, "daily", body.get("enabled") is True)
            diag.state["rosterDaily"] = body.get("enabled") is True
        return "已保存"
    if op == "automatic":
        try:
            opts = options(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        with s.lock:
            if db.setting(s.c, "task") != "running":
                raise HTTPException(409, "请先启动或继续采集")
        if not monitor.start(opts):
            raise HTTPException(409, "已有自动任务正在运行")
        return "已安排自动补采，请保持专用 Chrome 窗口打开"
    if op == "open":
        monitor.start()
        return "正在启动"
    if op == "close":
        monitor.stop()
        return "已请求关闭"
    if op == "task" and body.get("task") == "stopped":
        monitor.stop()
    with s.lock:
        c = s.c
        try:
            if op == "backup":
                return db.backup(c, s.folder).name
            if op == "check":
                db.check(c)
                diag.log("database.verified")
                return db.counts(c)
            if op in ("restore", "import", "archiveAuthors"):
                if paid.busy():
                    raise ValueError("请等 API 补采停止后再操作")
                paid.ticket = None
            if op == "restore":
                if monitor.busy or monitor.request:
                    raise ValueError("请先停止自动补采")
                db.restore(c, s.folder, body["name"])
                s.changed()
                return "已恢复，原状态已备份"
            if op in ("import", "archiveAuthors"):
                try:
                    path = Path(body["path"].strip().strip('"'))
                    if not path.is_absolute() or str(path).startswith("\\\\"):
                        raise ValueError("请输入本地绝对路径")
                    if op == "import":
                        from .archive_guard import verify_archive
                        verify_archive(c, path)
                    if op == "archiveAuthors":
                        db.backup(c, s.folder)
                        with c:
                            result = like_tools.match_archive(c, path)
                        return f"新增作者关联 {result['matched']} 条，其中回复 {result['replies']} 条、媒体来源 {result['media']} 条。跳过冲突 {result['conflicts']} 条。"
                    result = db.load(
                        c,
                        path,
                        s.folder,
                        body.get("complete", False),
                        archive_only=True,
                    )
                    if path.is_dir():
                        folder = (
                            path / "data"
                            if (path / "data/account.js").is_file()
                            else path
                        )
                        if (
                            (folder / "account.js").is_file()
                            and (folder / "like.js").is_file()
                            and any(
                                db.allowed(p) and p.name.lower().startswith("tweet")
                                for p in folder.iterdir()
                            )
                        ):
                            with c:
                                matched = like_tools.match_archive(c, folder)
                            result.append(
                                {
                                    "本地匹配点赞作者": matched["matched"],
                                    "跳过冲突": matched["conflicts"],
                                }
                            )
                    diag.log("database.verified")
                    return result
                finally:
                    s.changed()
            with c:
                if op == "task":
                    task = body["task"]
                    if task not in ("running", "paused", "stopped"):
                        raise ValueError("任务无效")
                    if task != "running":
                        paid.stop.set()
                    c.execute("update settings set v=? where k='task'", (task,))
                    diag.log(
                        "collection."
                        + {
                            "running": "started",
                            "paused": "paused",
                            "stopped": "finished",
                        }[task]
                    )
                elif op == "createGroup":
                    label = str(body.get("label", "")).strip()
                    if (
                        not label
                        or len(label) > 32
                        or label in db.groups(c)
                        or any(ord(x) < 32 for x in label)
                    ):
                        raise ValueError("分组名应为 1–32 个字符且不能重复")
                    row = c.execute(
                        "select v from settings where k='custom_groups'"
                    ).fetchone()
                    extra = json.loads(row[0]) if row else []
                    c.execute(
                        "insert or replace into settings values('custom_groups',?)",
                        (json.dumps(extra + [label]),),
                    )
                elif op == "group":
                    if body.get("group") is not None and body["group"] not in db.groups(
                        c
                    ):
                        raise ValueError("分组无效")
                    if not body["keys"] or (
                        body.get("note") is not None and len(body["note"]) > 500
                    ):
                        raise ValueError("请选择账号，备注最多 500 字")
                    for k in body["keys"]:
                        if not c.execute(
                            "update users set label=coalesce(?,label),note=coalesce(?,note) where k=?",
                            (body.get("group"), body.get("note"), k),
                        ).rowcount:
                            raise ValueError("账号已更新，请刷新后重试")
                elif op == "weights":
                    w = {k: float(body[k]) for k in WEIGHTS}
                    if (
                        any(
                            not math.isfinite(v) or not 0 <= v <= 10000
                            for v in w.values()
                        )
                        or w["halfLife"] < 1
                    ):
                        raise ValueError("权重范围 0–10000，半衰期至少 1 天")
                    c.execute(
                        "update settings set v=? where k='weights'", (json.dumps(w),)
                    )
                else:
                    raise ValueError("未知操作")
            s.changed()
            return "已保存"
        except Exception as e:
            diag.error(
                e,
                op
                if op
                in ("import", "backup", "restore", "check", "weights", "task", "group")
                else "action",
            )
            raise HTTPException(
                400, str(e)[:160] if isinstance(e, ValueError) else type(e).__name__
            ) from None


app.mount("/", StaticFiles(directory=FRONT, html=True), name="frontend")
