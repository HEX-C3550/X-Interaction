"""Queue observed gaps only. No paid reads and no changes to social relationships."""

import time
from datetime import datetime, timezone

from . import coverage
from . import store as db


def published(i):
    if not (16 <= len(i) <= 19 and i.isascii() and i.isdigit() and int(i) < 2**63):
        return None
    seconds = ((int(i) >> 22) + 1288834974657) / 1000
    if seconds > time.time() + 300:
        return None
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(
        timespec="milliseconds"
    )


def backfill(c):
    with c:
        rows = c.execute(
            """select i from tweets where u=(select k from user_aliases where handle=?)
        and (created is null or created='') and length(i) between 16 and 19""",
            (db.ME,),
        ).fetchall()
        for (i,) in rows:
            dt = published(i)
            if dt:
                c.execute(
                    """update tweets set created=?, missing=json_set(
                case when json_valid(missing) and json_type(missing)='object' then missing else '{}' end,
                '$.created_at','POST_ID') where i=?""",
                    (dt, i),
                )


def observed(c, i):
    # This row is created only on a fresh extension observation of our own post.
    c.execute(
        """insert into settings(k,v)
        select 'fresh:'||i, json_object('count',likes,'seen',unixepoch(),'tries',0,'next',0)
        from tweets where i=? and u=(select k from user_aliases where handle=?)
        and likes>0 and not conflict and coalesce(kind,'')!='repost'
        on conflict(k) do update set v=excluded.v
        where json_extract(settings.v,'$.count')<>json_extract(excluded.v,'$.count')""",
        (i, db.ME),
    )


def claim(c, reserve=None):
    now = int(time.time())
    with c:
        # Seed existing recent posts once at upgrade, never scan the entire archive as work.
        if not c.execute("select 1 from settings where k='freshSeed'").fetchone():
            for (i,) in c.execute(
                """select i from tweets where u=(select k from user_aliases where handle=?)
              and datetime(created)>=datetime('now','-1 day') and likes>0""",
                (db.ME,),
            ).fetchall():
                observed(c, i)
            c.execute("insert into settings values('freshSeed','1')")
        c.execute(
            """delete from settings where k glob 'fresh:*' and json_extract(v,'$.seen')<?""",
            (now - 7 * 86400,),
        )
        row = c.execute(
            f"""select t.i,t.likes,json_extract(s.v,'$.tries') tries
          from settings s join tweets t on t.i=substr(s.k,7) {coverage.JOINS}
          where s.k glob 'fresh:*' and t.u=(select k from user_aliases where handle=?)
          and {coverage.OPEN} and {coverage.WEB_READY}
          and t.likes=json_extract(s.v,'$.count') and json_extract(s.v,'$.next')<=?
          and json_extract(s.v,'$.tries')<3
          order by datetime(t.created)>=datetime('now','-1 day') desc,tries,t.created desc,t.i desc limit 1""",
            (db.ME, now),
        ).fetchone()
        if row:
            i, n, tries = row
            if reserve and not reserve(i, 60):
                return None
            c.execute(
                """update settings set v=json_set(v,'$.tries',?,'$.next',?) where k=?""",
                (tries + 1, now + (900, 7200, 86400)[tries], "fresh:" + i),
            )
            return dict(id=i, count=n)
    return None
