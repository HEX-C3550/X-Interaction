"""Read-only task coverage and current candidate queues. Never create paid tickets."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from . import auto, coverage, like_tools, liking_users, parents, store, xapi
from .period import RANGE_SQL, validate


def snapshot(folder, kind, start="", end="", skip="off"):
    with closing(store.readonly(folder / "index.sqlite")) as c:
        c.row_factory = sqlite3.Row
        c.execute("begin")
        return summary(c, kind, start, end, skip)


def summary(c, kind, start="", end="", skip="off"):
    validate(start, end)
    like_tools.rule(skip)
    if kind not in ("tasks", "paid"):
        raise ValueError("未知采集页面")
    owner = c.execute(
        "select k from user_aliases where handle=?", (store.ME,)
    ).fetchone()
    me = owner[0] if owner else "@" + store.ME
    params = dict(me=me, start=start, end=end)
    rows = []

    def add(mode, done, left, unit, note):
        rows.append(dict(mode=mode, done=done, left=left, unit=unit, note=note))

    def count(query, **args):
        return c.execute("select count(*) " + query, params | args).fetchone()[0]

    own = (
        f"from tweets t where t.u=:me and coalesce(t.kind,'')!='repost' and {RANGE_SQL}"
    )
    given = f"from likes l join tweets t using(i) where l.b=:me and {RANGE_SQL}"

    def checked(mode):
        return count(
            own
            + " and exists(select 1 from collection_progress p where p.i=t.i and p.mode=:mode and p.state in ('observed','partial'))",
            mode=mode,
        )

    def upstream(focused=False):
        return count(
            f"""from tweets p where p.u<>:me and p.conflict=0 and coalesce(p.kind,'') not in ('unavailable','repost')
            and (p.parent is not null or p.root=1 or p.conv=p.i)
            and (:focus=0 or p.target=:me)
            and exists(select 1 from tweets t where t.parent=p.i and t.u=:me and t.conflict=0
             and coalesce(t.target,'')<>:me and coalesce(t.kind,'')!='repost' and {RANGE_SQL})""",
            focus=focused,
        )

    def incoming():
        return count(f"""from tweets t left join tweets p on p.i=t.parent where t.u<>:me and t.conflict=0
          and coalesce(p.conflict,0)=0 and coalesce(p.u,t.target)=:me and {RANGE_SQL}""")

    size = count(own)

    def jobs(mode):
        return auto.candidates(c, mode, 0, size, start, end, skip)

    # Both views use identical scopes in this SQLite read transaction.
    lists = jobs("likes")
    _, queue = liking_users.plan_queue(c, me, "", False, start, end, skip)
    parent_args = dict(start=start, end=end)
    parent_known = upstream()
    parent_left = len(parents.pending(c, me, **parent_args))
    parent_missing = len(parents.pending(c, me, include_blocked=True, **parent_args))
    archive = given + " and l.source='like.js'"
    authors = xapi.liked_without_author(c, me, start=start, end=end, count_only=True)
    known = count(given + " and t.u is not null")
    unknown_authors = count(given + " and t.u is null")
    web_authors = count(
        archive
        + " and t.u is null and t.conflict=0 and coalesce(t.kind,'')!='unavailable'"
    )
    # Positive counters, unknown counters and completed API reads are distinct.
    web_unknown = sum(n is None for _, _, n in lists)
    stats = c.execute(
        f"""with scope as (
        select t.i,t.likes, t.conflict or coalesce(t.kind,'')='unavailable' as blocked,
          {coverage.DONE} as complete, {coverage.API_DONE} as api_done,
          (coalesce(wp.state in ('observed','partial'),0) or exists(
            select 1 from likes b where b.i=t.i and b.b<>:me and b.source in ('extension','automatic','playwright'))) as web_read,
          xp.i is not null as api_read
        from tweets t {coverage.JOINS}
        where t.u=:me and coalesce(t.kind,'')!='repost' and {RANGE_SQL})
        select count(*) filter(where not blocked and complete and (likes>0 or api_done)) as done,
          count(*) filter(where not blocked and not complete and likes>0) as gap,
          count(*) filter(where not blocked and not complete and likes is null) as unknown,
          count(*) filter(where blocked and (likes>0 or likes is null)) as blocked,
          count(*) filter(where web_read) as web,
          count(*) filter(where api_read) as api,
          count(*) filter(where web_read or api_read) as visited,
          count(*) filter(where not blocked and complete and (likes>0 or api_done) and not web_read and not api_read) as other,
          count(*) filter(where web_read and not complete and not blocked) as partial
        from scope""",
        params,
    ).fetchone()
    shared = [
        dict(
            name="补查回复上级",
            done=parent_known,
            gap=parent_missing,
            blocked=parent_missing - parent_left,
            web=parent_left,
            api=parent_left,
            note="缺口含暂不可查。API 未返回的上级暂缓 7 天，网页已查的上级暂缓 24 小时。",
        ),
        dict(
            name="点赞名单",
            done=stats["done"],
            gap=stats["gap"],
            blocked=stats["blocked"],
            web=len(lists),
            api=queue["pending_posts"],
            note=f"网页已读 {stats['web']:,}，API 已读 {stats['api']:,}，合并去重 {stats['visited']:,}。其他来源已补齐 {stats['other']:,}。网页未补齐 {stats['partial']:,}，API 待续页 {queue['unfinished_posts']:,}。网页可查含 {web_unknown:,} 帖赞数未知。单赞暂缓 {queue['deferred_posts']:,} 帖。",
        ),
        dict(
            name="我点赞的帖子作者",
            done=known,
            gap=unknown_authors,
            blocked=unknown_authors - authors,
            web=web_authors,
            api=authors,
            note="网页匹配 like.js。暂不可查指 API 因冲突或近期不可用跳过的帖子。",
        ),
    ]
    if kind == "tasks":
        detail = jobs("detail")
        unknown = sum(n is None for _, _, n in detail)
        d = checked("detail")
        l = checked("likes")
        add("parents", parent_known, parent_left, "帖", "当前可查上级 ID")
        add(
            "account",
            count(f"""from collection_progress p join tweets t using(i)
          where p.mode='account_detail' and p.state='observed' and {RANGE_SQL}"""),
            None,
            "页",
            "各指定账号已读详情合计。主页与回复没有可靠总数，本批详情数在两页扫描后更新。",
        )
        hits = count(
            archive
            + " and exists(select 1 from evidence e where e.i=t.i and e.source='liked-page')"
        )
        add(
            "favorites",
            known,
            web_authors,
            "帖",
            f"已知作者 / 网页可匹配，本页补到 {hits:,} 帖",
        )
        ranked = like_tools.profiles(c, me, -1, start, end, include_recent=True)
        progress = {
            h: state
            for h, state in c.execute(
                "select i,state from collection_progress where mode='profiles' and julianday(at)>julianday('now','-1 day')"
            )
        }
        add(
            "profiles",
            sum(progress.get(h) == "observed" for _, h, _ in ranked),
            sum(h not in progress for _, h, _ in ranked),
            "账号",
            "按互动量选人，近 24 小时已读 / 当前可查",
        )
        add(
            "detail",
            d,
            len(detail),
            "页",
            f"详情页已读 / 可查，待查中 {unknown:,} 页回复数未知。库内回复线索 {incoming():,} 条",
        )
        add(
            "likes",
            stats["done"],
            len(lists),
            "帖",
            "跨渠道已完成 / 网页可查，含赞数未知",
        )
        add(
            "feed",
            count(own + " and (t.parent is not null or t.target is not null)"),
            None,
            "帖",
            "库内本人回复，时间线没有可靠总数",
        )
        add(
            "context",
            checked("context"),
            len(jobs("context")),
            "页",
            "已读上下文 / 仍可查的本人回复",
        )
        add(
            "all",
            l + d,
            len(detail) + len(lists),
            "页",
            "合计详情与名单页，另读一次时间线",
        )
    else:
        a = xapi.archive(c)
        for mode, focused in (("bridges", True), ("parents", False)):
            add(
                mode,
                upstream(focused) if focused else parent_known,
                len(parents.pending(c, me, True, start=start, end=end))
                if focused
                else parent_left,
                "帖",
                "上级关系已知 / 可补查，暂不可用另计",
            )
        for mode in ("incoming", "new"):
            key = xapi.search_key(mode, start, end)
            saved = c.execute("select v from settings where k=?", (key,)).fetchone()
            span = json.loads(saved[0]) if saved else {}
            search_stats = c.execute(
                "select v from settings where k=?", ("reads_" + key,)
            ).fetchone()
            total = json.loads(search_stats[0]) if search_stats else {}
            read = total.get("read", 0) if search_stats or not saved else None
            note = "当前范围还没有搜索进度"
            if span.get("next_token"):
                note = "有下一页，继续上次搜索"
            elif span.get("end_time"):
                note = (
                    "已搜至 " + span["end_time"][:19].replace("T", " ") + " UTC（不含）"
                )
            extra = (
                f"库内回复线索 {incoming():,} 条"
                if mode == "incoming"
                else "默认从存档之后开始"
            )
            add(mode, read, None, "条", note + "。" + extra)
        valid = own + " and t.conflict=0"
        for mode in ("gaps", "missing", "relations", "refresh"):
            scoped = valid
            if mode == "refresh":
                if not (start or end):
                    scoped += " and " + xapi.LOOKUP["refresh"]
                done = count(
                    scoped
                    + " and exists(select 1 from collection_progress p where p.i=t.i and p.mode='xapi' and p.state='ok' and date(p.at)=date('now'))"
                )
                note = "今日已更新 / 可刷新，默认近 30 天"
            else:
                if mode == "relations":
                    scoped += " and (t.parent is not null or t.target is not null)"
                done = count(scoped + " and not (" + xapi.LOOKUP[mode] + ")")
                note = "字段已齐 / 可补缺" + (
                    "，仅统计有回复线索的帖子" if mode == "relations" else ""
                )
            add(mode, done, len(xapi.targets(c, me, mode, start, end)), "帖", note)
        add(
            "authors",
            known,
            authors,
            "帖",
            "已知作者 / API 可补作者",
        )
        add(
            "likers",
            stats["done"],
            queue["pending_posts"],
            "帖",
            f"跨渠道已完成，待查含 {queue['unfinished_posts']:,} 帖续页，另暂缓 {queue['deferred_posts']:,} 帖",
        )
        if not a:
            for r in rows:
                r["note"] += "。需先导入本人存档"
    return dict(rows=rows, shared=shared, time=datetime.now(timezone.utc).isoformat())
