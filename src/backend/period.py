"""Inclusive UTC post dates for collection. Never interpret a post ID as a like date."""

from datetime import date, timedelta

from indexer import date as post_date


def validate(start="", end=""):
    for value in (start, end):
        try:
            if value != "" and (
                not isinstance(value, str)
                or date.fromisoformat(value).isoformat() != value
                or value > "9999-12-30"
            ):
                raise ValueError
        except ValueError:
            raise ValueError("日期请使用 YYYY-MM-DD") from None
    if start and end and start > end:
        raise ValueError("开始日期不能晚于结束日期")
    return start, end


def next_day(day):
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def matches(i, created, start, end):
    if not start and not end:
        return True
    day = post_date(i, created or "")
    return bool(day and start <= day and (not end or day <= end))


# t.created is stored in UTC. Like archives often supply only a Snowflake ID.
DAY_SQL = """coalesce(substr(nullif(t.created,''),1,10),
        case when length(t.i) between 16 and 19 then
        date(((cast(t.i as integer)>>22)+1288834974657)/1000,'unixepoch') end)"""
RANGE_SQL = f"""((:start='' and :end='') or {DAY_SQL} between :start and coalesce(nullif(:end,''),'9999-12-31'))"""
