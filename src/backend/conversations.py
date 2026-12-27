"""Alternating, directly linked replies involving the local account."""

from collections import Counter


def conversations(
    a,
    *,
    q="",
    fan=False,
    group="",
    start="",
    end="",
    starter="",
    pending="",
    min_rounds=1,
    sort="",
    desc=True,
    offset=0,
    limit=40,
):
    me, users = a["me"], a["users"]
    posts = {
        p["i"]: p
        for p in a["posts"]
        if p["status"] not in ("CONFLICT", "UNAVAILABLE") and p["u"]
    }
    # A reply belongs to exactly one pair. Never bridge a third party or self reply.
    peers = {}
    for i, p in posts.items():
        parent = posts.get(p["parent"])
        if parent and (p["u"] == me) != (parent["u"] == me):
            peers[i] = parent["u"] if p["u"] == me else p["u"]
    continued = {
        posts[i]["parent"]
        for i, k in peers.items()
        if peers.get(posts[i]["parent"]) == k
    }
    rows = []
    needle = q.strip().lstrip("@").lower()
    starts = {}
    for leaf, k in peers.items():
        if leaf in continued:
            continue
        user = users.get(k, {})
        if (fan and not user.get("fan")) or (group and user.get("label") != group):
            continue
        path = []
        i = leaf
        while peers.get(i) == k:
            path.append(i)
            i = posts[i]["parent"]
        rounds = len(path) // 2
        if rounds < min_rounds:
            continue
        first = posts[path[-1]]
        at = first["created"]
        if (start or end) and (
            not at or (start and at[:10] < start) or (end and at[:10] > end)
        ):
            continue
        opening = posts[i]
        who = "me" if first["u"] == me else "other"
        if (
            opening["reply"]
            and opening["parent"] not in posts
            and opening["target"] in (None, first["u"])
        ):
            who = "unknown"
        waiting = "other" if posts[leaf]["u"] == me else "me"
        if (starter and starter != who) or (pending and pending != waiting):
            continue
        ids = [i, *reversed(path)]
        if needle and not any(
            needle in str(v or "").lower()
            for v in (k, user.get("name"), user.get("handle"), user.get("id"), *ids)
        ):
            continue
        starts[first["i"]] = who
        rows.append(
            dict(
                k=k,
                name=user.get("name"),
                firstPost=i,
                starter=who,
                rounds=rounds,
                replyCount=len(path),
                pending=waiting,
                startedAt=at,
                lastAt=posts[leaf]["created"],
                lastPost=leaf,
                gap=(posts[leaf]["replies"] or 0) > posts[leaf]["knownReplies"],
                path=ids,
            )
        )
    if sort not in {
        "k",
        "name",
        "firstPost",
        "starter",
        "rounds",
        "replyCount",
        "pending",
        "startedAt",
        "lastAt",
        "lastPost",
        "gap",
    }:
        sort = "lastAt"
    rows.sort(key=lambda r: (r[sort] is not None, r[sort], r["lastPost"]), reverse=desc)
    page = rows[offset : offset + limit] if limit else rows
    for row in page:
        row["path"] = [
            dict(
                i=i,
                author="me" if posts[i]["u"] == me else "other",
                at=posts[i]["created"],
            )
            for i in row["path"]
        ]
    return dict(
        rows=page,
        total=len(rows),
        starts=Counter(starts.values()),
        longest=max((r["rounds"] for r in rows), default=0),
        users={k: users[k] for k in {r["k"] for r in page} if k in users},
        me=me,
    )
