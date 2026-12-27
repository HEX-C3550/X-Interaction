"""One completion rule for the web, background extension and paid reader.
All queries use t=tweets, xp=API progress and wp=browser progress.
"""

JOINS = """
 left join collection_progress xp on xp.mode='xlikers' and xp.i=t.i
 left join collection_progress wp on wp.mode='likes' and wp.i=t.i
"""
COUNT = "(select count(*) from likes l where l.i=t.i)"
# Exhausting the cursor is evidence that all available accounts were read, even
# when the public counter includes inaccessible accounts. A partial page isn't.
API_DONE = (
    "(coalesce(xp.state='done',0) and coalesce(t.likes,0)<=coalesce(xp.expected,0))"
)
WEB_DONE = """(coalesce(wp.state='observed',0) and wp.expected>0
 and wp.seen>=wp.expected and coalesce(t.likes,0)<=wp.expected)"""
DONE = f"""({API_DONE} or coalesce({WEB_DONE},0) or
 (t.likes is not null and t.likes <= {COUNT}))"""
OPEN = f"""(t.conflict=0 and coalesce(t.kind,'') not in ('repost','unavailable') and not {DONE})"""
WEB_READY = """(wp.i is null or julianday(wp.at)<julianday('now','-1 day')
 or t.likes>coalesce(wp.expected,0))"""
# If the counter grew after a partially read page, an old cursor can miss new users.
CONTINUE = "(xp.state like 'next:%' and coalesce(t.likes,0)<=coalesce(xp.expected,0))"


def web_target(c, i):
    return c.execute(
        f"""select t.likes from tweets t {JOINS}
    where t.i=? and {OPEN} and {WEB_READY}""",
        (i,),
    ).fetchone()
