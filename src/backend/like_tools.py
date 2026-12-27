"""Keep unverified liker suggestions separate from verified post authors."""

import json
import re
from collections import defaultdict

from indexer import uid, user

from . import store as db
from .period import RANGE_SQL


def rule(value):
    if value not in ("off", "mutual", "direct"):
        raise ValueError("请选择有效的单赞推测范围")
    return value


# Only the author of the direct parent is a candidate. Never use thread ownership.
PREDICTIONS = f"""
select t.i,t.parent,t.created,p.u as k,u.handle,u.name,l.b,
  (exists(select 1 from tweets x where x.parent=t.i and x.u=p.u and x.conflict=0 and (x.target is null or x.target=:me))
    or p.target=:me or exists(select 1 from tweets a where a.i=p.parent and a.u=:me and a.conflict=0)) as mutual
from tweets t join tweets p on p.i=t.parent join users u on u.k=p.u
left join likes l on l.i=t.i
left join collection_progress s on s.i=t.i and s.mode='xlikers'
where t.u=:me and t.likes=1 and t.conflict=0 and p.conflict=0 and p.u<>:me
and (t.target is null or t.target=p.u) and coalesce(p.kind,'') not in ('repost','unavailable')
and coalesce(t.kind,'') not in ('repost','unavailable') and {RANGE_SQL}
and ((l.b is null and s.i is null) or (l.b is not null and not exists(
  select 1 from likes b where b.i=t.i and b.b<>l.b)))
"""


def deferred(c, me, choice, start="", end=""):
    if rule(choice) == "off":
        return set()
    return {
        i
        for i, _, _, _, _, _, _, mutual in c.execute(
            PREDICTIONS + " and l.b is null", dict(me=me, start=start, end=end)
        )
        if choice == "direct" or mutual
    }


def suggestions(c, me, start, end, q, fan, group, offset, limit, sort, desc):
    rows = []
    stats = {level: dict(known=0, hits=0, pending=0) for level in ("mutual", "direct")}
    sql = (
        PREDICTIONS
        + """ and (:fan=0 or u.k in (select k from followers)) and (:grp='' or u.label=:grp)
    and (:q='' or instr(lower(u.handle),:q) or instr(lower(u.name),:q) or instr(t.i,:q) or instr(u.k,:q))"""
    )
    for i, parent, created, k, h, name, b, mutual in c.execute(
        sql,
        dict(me=me, start=start, end=end, q=q.lower().lstrip("@"), fan=fan, grp=group),
    ):
        level = "mutual" if mutual else "direct"
        item = stats[level]
        if b:
            item["known"] += 1
            item["hits"] += int(b == k)
            continue
        item["pending"] += 1
        rows.append(
            dict(
                i=i,
                parent=parent,
                created=created,
                k=k,
                handle=h,
                name=name,
                reason="有来回回复" if mutual else "仅直接回复",
                mutual=bool(mutual),
            )
        )
    key = (
        sort if sort in ("created", "i", "k", "name", "parent", "reason") else "mutual"
    )
    rows.sort(
        key=lambda r: (
            r[key] if r[key] is not None else "",
            r["created"] or "",
            r["i"],
        ),
        reverse=desc,
    )
    page = rows[offset : offset + limit] if limit else rows[offset:]
    return dict(
        rows=page,
        total=len(rows),
        users={r["k"]: dict(handle=r["handle"]) for r in page},
        stats=stats,
        me=me,
    )


def profiles(c, me, limit, start, end, handle="", include_recent=False):
    if handle:
        return [("profiles", handle, None)]
    sql = f"""with interactions(k) as (
      select coalesce(p.u,t.target) from tweets t left join tweets p on p.i=t.parent
       where t.u=:me and t.conflict=0 and t.parent is not null and coalesce(p.conflict,0)=0 and {RANGE_SQL}
      union all select t.u from tweets t join tweets p on p.i=t.parent
       where p.u=:me and t.conflict=0 and p.conflict=0 and {RANGE_SQL}
      union all select case when l.b=:me then t.u else l.b end from likes l join tweets t using(i)
       where (t.u=:me or l.b=:me) and t.conflict=0 and {RANGE_SQL}
    )
    select u.handle,count(*) n from interactions x join users u on u.k=x.k
    where u.k<>:me and u.handle is not null and (:include_recent or not exists(
      select 1 from collection_progress p where p.mode='profiles' and p.i=u.handle
      and julianday(p.at)>julianday('now','-1 day')))
    group by u.handle order by n desc,u.handle limit :cap"""
    return [
        ("profiles", h, None)
        for h, _ in c.execute(
            sql,
            dict(me=me, cap=limit, start=start, end=end, include_recent=include_recent),
        )
        if user(h) and h != db.ME
    ]


def save_given(c, me, rows):
    """Only store a new like with an explicit positive state on the same card."""
    added = 0
    for row in rows:
        i = uid(row.get("tweet_id"))
        author = user(row.get("author_handle"))
        if row.get("liked_by_me") is not True or not i or not author:
            continue
        if c.execute("select 1 from likes where i=? and b=?", (i, me)).fetchone():
            continue
        num = uid(row.get("author_id"))
        alias = c.execute(
            "select k from user_aliases where handle=?", (author,)
        ).fetchone()
        if num and alias and alias[0] not in ("@" + author, num):
            continue
        old = c.execute("select u,conflict from tweets where i=?", (i,)).fetchone()
        # A conflict in the reply chain does not invalidate a directly observed
        # like on this exact post. Keep its disputed author/parent unchanged.
        if not old or (not old[0] and not old[1]):
            db.post(
                c,
                dict(
                    tweet_id=i,
                    author_handle=author,
                    author_id=num or None,
                    display_name=row.get("display_name"),
                    created_at=row.get("created_at"),
                ),
                "my-like",
            )
        db.like(c, i, me, "my-like")
        added += 1
    return added


def match_profile(c, me, handle, rows):
    # Only add author evidence for IDs already present in my likes archive.
    matched = 0
    for row in rows:
        i = uid(row.get("tweet_id"))
        author = user(row.get("author_handle"))
        if not i or not author or (handle is not None and author != handle):
            continue
        target = c.execute(
            """select t.i from tweets t join likes l using(i)
            where t.i=? and t.u is null and t.conflict=0 and l.b=?
            and (? or l.source='like.js')""",
            (i, me, handle is not None),
        ).fetchone()
        if not target:
            continue
        num = uid(row.get("author_id"))
        alias = c.execute(
            "select k from user_aliases where handle=?", (author,)
        ).fetchone()
        if num and alias and alias[0] not in ("@" + author, num):
            continue
        db.post(
            c,
            dict(
                tweet_id=i,
                author_handle=author,
                author_id=num or None,
                created_at=row.get("created_at"),
            ),
            "liked-profile" if handle is not None else "liked-page",
        )
        matched += 1
    return matched


def archive_rows(path):
    raw = path.read_text("utf-8-sig").strip()
    rows = json.loads(
        re.sub(r"^window[.]YTD[.]\w+[.]part\d+\s*=\s*", "", raw).removesuffix(";")
    )
    if not isinstance(rows, list):
        raise ValueError("存档格式错误")
    return rows


def match_archive(c, path):
    if path.is_file():
        path = path.parent
    if (path / "data" / "account.js").is_file():
        path = path / "data"
    if not (path / "account.js").is_file():
        raise ValueError("请指定包含 account.js 和 tweets.js 的存档目录")
    account = archive_rows(path / "account.js")[0]["account"]
    owner = c.execute("select k from user_aliases where handle=?", (db.ME,)).fetchone()
    if (
        not owner
        or user(account.get("username")) != db.ME
        or uid(account.get("accountId")) != owner[0]
    ):
        raise ValueError("存档与已导入账号不符")
    me = owner[0]
    files = [
        f
        for f in path.iterdir()
        if re.fullmatch(r"tweets?(?:[-_]part[0-9]+)?[.]js", f.name, re.I)
    ]
    if not files:
        raise ValueError("找不到 tweets.js")
    pairs = defaultdict(set)
    sources = {}

    def add(i, k, src):
        if uid(i) and uid(k):
            pairs[str(i)].add(str(k))
            sources[str(i)] = src

    for f in files:
        for record in archive_rows(f):
            t = record.get("tweet", record)
            add(
                t.get("in_reply_to_status_id_str"),
                t.get("in_reply_to_user_id_str"),
                "archive-reply-author",
            )
            for key in ("entities", "extended_entities"):
                for m in (t.get(key) or {}).get("media", []) or []:
                    add(
                        m.get("source_status_id_str"),
                        m.get("source_user_id_str"),
                        "archive-media-author",
                    )
    counts = dict(matched=0, replies=0, media=0, conflicts=0)
    for i, authors in pairs.items():
        row = c.execute(
            "select t.u,t.conflict from tweets t join likes l using(i) where t.i=? and l.b=?",
            (i, me),
        ).fetchone()
        if not row:
            continue
        if row[1] or len(authors) != 1 or row[0] and row[0] not in authors:
            counts["conflicts"] += 1
            continue
        if row[0]:
            continue
        db.post(c, dict(tweet_id=i, author_id=next(iter(authors))), sources[i])
        counts["matched"] += 1
        counts["media" if sources[i] == "archive-media-author" else "replies"] += 1
    return counts
