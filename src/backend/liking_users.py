"""Only user lists on owned posts. Progress and liker pairs commit together."""

import re

from indexer import uid, user

from . import coverage, like_tools
from . import store as db
from .period import RANGE_SQL

SQL = f"""select t.i,t.likes,case when xp.state like 'next:%' and not {coverage.CONTINUE}
    then 'restart' else xp.state end,xp.expected
    from tweets t {coverage.JOINS}
    where {RANGE_SQL} and t.u=:me and {coverage.OPEN}
      and (:post='' or t.i=:post)
      and (t.likes>0 or :post!='' or {coverage.CONTINUE})
    order by case when {coverage.CONTINUE} then 0 else 1 end,
      case when :priority then t.likes-{coverage.COUNT} end desc,
      t.created desc,t.i desc"""


def candidates(c, me, post="", priority=False, start="", end=""):
    if not isinstance(post, str) or post and not re.fullmatch("[1-9][0-9]{0,18}", post):
        raise ValueError("请输入本人帖子数字 ID")
    return [
        (i, n, state)
        for i, n, state, _ in c.execute(
            SQL, dict(start=start, end=end, me=me, post=post, priority=priority is True)
        )
        if re.fullmatch("[1-9][0-9]{0,18}", i)
    ]


def plan_queue(c, me, post, priority, start, end, skip):
    jobs = candidates(c, me, post, priority, start, end)
    before = len(jobs)
    if not post and skip != "off":
        omit = like_tools.deferred(c, me, skip, start, end)
        jobs = [row for row in jobs if row[0] not in omit]
    return jobs, dict(**queue_counts(jobs), deferred_posts=before - len(jobs))


def queue_counts(jobs):
    return dict(
        pending_posts=len(jobs),
        unfinished_posts=sum(
            bool(state and state.startswith("next:")) for _, _, state in jobs
        ),
        recheck_posts=sum(state == "done" for _, _, state in jobs),
    )


def save(c, me, i, items, cursor, expected):
    saved = added = 0
    for item in items:
        num = uid(item.get("id"))
        if not num or num == me:
            continue
        h = user(item.get("username"))
        alias = c.execute("select k from user_aliases where handle=?", (h,)).fetchone()
        if h == db.ME or alias and alias[0] not in ("@" + h, num):
            h = None
        key = db.person(c, h, num, item.get("name"))
        if not c.execute("select 1 from likes where i=? and b=?", (i, key)).fetchone():
            db.like(c, i, key, "xapi-likers")
            added += 1
        saved += 1
    state = "next:" + cursor if cursor else "done"
    c.execute(
        "insert or replace into collection_progress values('xlikers',?,?,?,?,?)",
        (i, db.now(), state, saved, expected),
    )
    return saved, added
