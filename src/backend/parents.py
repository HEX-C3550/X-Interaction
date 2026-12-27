"""Missing direct parents of my own replies. Never infer that a parent replied to me."""

import re
from datetime import datetime, timedelta, timezone

from .period import RANGE_SQL


def pending(
    c,
    me,
    focused=False,
    days=0,
    web=False,
    limit=-1,
    start="",
    end="",
    include_blocked=False,
):
    since = (
        (datetime.now(timezone.utc) - timedelta(days=days - 1)).date().isoformat()
        if days and not (start or end)
        else ""
    )
    sql = f"""select t.parent, max(case when p.target=:me then 1 else 0 end) as hint
      from tweets t left join tweets p on p.i=t.parent
      left join collection_progress a on a.mode='xapi' and a.i=t.parent
      left join collection_progress w on w.mode='parents' and w.i=t.parent
      where {RANGE_SQL} and t.u=:me and t.parent is not null and t.conflict=0 and coalesce(t.kind,'')!='repost'
      and coalesce(t.created,'')>=:since and coalesce(t.target,'')<>:me
      and coalesce(p.u,'')<>:me and coalesce(p.conflict,0)=0
      and coalesce(p.kind,'') not in ('repost','unavailable')
      and (p.u is null or (p.parent is null and coalesce(p.root,0)=0 and p.conv is not p.i))
      and (:focused=0 or p.target=:me)
      and (:all_missing or a.i is null or (a.state!='ok' and julianday(a.at)<julianday('now','-7 days')))
      and (:all_missing or w.i is null or julianday(w.at)<julianday('now','-1 day'))
      group by t.parent
      order by hint desc,max(t.created) desc,t.parent desc limit :cap"""
    return [
        i
        for i, _ in c.execute(
            sql,
            dict(
                start=start,
                end=end,
                me=me,
                since=since,
                focused=focused,
                all_missing=include_blocked,
                cap=limit,
            ),
        )
        if re.fullmatch("[1-9][0-9]{0,18}", i)
    ]
