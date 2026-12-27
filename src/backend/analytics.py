import json
import math
from collections import Counter, defaultdict
from datetime import date, datetime, timezone

from relations import streak

from .store import ME, setting

WEIGHTS = dict(
    onRoot=5,
    onComment=3,
    main=2,
    comments=1,
    direct=2,
    days=3,
    mutual=4,
    streak=1,
    threads=1,
    halfLife=90,
)


def graph(rows):
    out = {}
    for i, r in rows.items():
        path = set()
        roots = set()
        j = i
        bad = False
        depth = None
        while j:
            if j in path:
                bad = True
                break
            path.add(j)
            v = rows.get(j)
            if not v:
                break
            if v["conflict"]:
                bad = True
                break
            if v["conv"]:
                roots.add(v["conv"])
            if v["root"]:
                roots.add(j)
                depth = len(path) - 1
            par = rows.get(v["parent"], {})
            if v["target"] and par.get("u") and par["u"] != v["target"]:
                bad = True
                break
            j = v["parent"]
        root = next(iter(roots), None)
        top = rows.get(root, {})
        bad = (
            bad
            or len(roots) > 1
            or top.get("parent")
            or top.get("conflict")
            or (top.get("conv") and top["conv"] != root)
        )
        owner = top.get("u")
        target = rows.get(r["parent"], {}).get("u") or r["target"]
        reply = bool(
            r["parent"] or target or root and root != i or r["kind"] == "reply"
        )
        status = (
            "CONFLICT"
            if bad
            else "UNAVAILABLE"
            if r["kind"] == "unavailable"
            else "CONFIRMED"
            if owner and r["u"] and (i == root or target and r["parent"])
            else "PARTIAL"
            if root or reply
            else "UNKNOWN"
        )
        if bad:
            root = owner = depth = target = None
        out[i] = dict(
            root=root,
            owner=owner,
            target=target,
            depth=depth,
            status=status,
            reply=reply,
        )
    return out


def score(events, w, today, *, directional=False):
    n = Counter()
    parts = Counter()
    dates = set()
    threads = set()
    kinds = Counter()
    for e in events:
        day = e["at"][:10] if e["at"] else ""
        if day:
            dates.add(day)
        if e["root"]:
            threads.add(e["root"])
        kind = e["action"]
        kinds[kind] += 1
        if e["direct"]:
            kinds["direct"] += 1
        key = (
            "direct"
            if e["direct"]
            else "comments"
            if kind in ("outside", "inside", "partial")
            else kind
        )
        if directional:
            if kind == "sent":
                key = "onRoot" if e["direct"] else "onComment"
            elif kind == "given":
                key = "main" if e["root"] == e["i"] else "comments"
            elif kind == "onUnknown":
                key = "onComment"
            elif kind == "unknown":
                key = "comments"
        n[key, day] += 1
        factor = (
            2 ** (-max(0, (today - date.fromisoformat(day)).days) / w["halfLife"])
            / math.sqrt(n[key, day])
            if day
            else 1
        )
        parts[key] += factor * w.get(key, 0)
    sent = kinds["sent"]
    received = sum(kinds[k] for k in ("onRoot", "onComment", "onUnknown"))
    comments = sum(kinds[k] for k in ("outside", "inside", "partial"))
    run = streak(dates)
    mutual = min(sent, received) > 0
    for k, v in dict(
        days=len(dates),
        threads=len(threads),
        streak=max(0, run - 1),
        mutual=int(mutual),
    ).items():
        parts[k] = w[k] * v
    last = max(dates, default=None)
    inactive = bool(
        last
        and (today - date.fromisoformat(last)).days >= 90
        and all(e["at"] for e in events)
    )
    label = (
        "长期未观察到互动"
        if inactive
        else "高频双向互动"
        if mutual and min(sent, received) >= 5
        else "普通双向互动"
        if mutual
        else "我单向主动"
        if sent
        else "对方单向主动"
        if received
        else "主要点赞评论"
        if comments > kinds["main"]
        else "主要点赞主帖"
        if kinds["main"] > comments
        else "仅有点赞"
        if events
        else "数据不足"
    )
    active = kinds["direct"] + kinds["onRoot"]
    return dict(
        sent=sent,
        received=received,
        comments=comments,
        **{
            k: kinds[k]
            for k in "direct onRoot onComment main inside outside partial given unknown".split()
        },
        days=len(dates),
        streak=run,
        last=last,
        threads=len(threads),
        balance=round(2 * min(sent, received) / (sent + received), 3)
        if sent + received
        else None,
        initiative=round(kinds["direct"] / active, 3) if active else None,
        label=label,
        score=round(sum(parts.values()), 2),
        parts={k: round(v, 3) for k, v in parts.items() if v},
        total=len(events),
    )


def network_rows(report, direction):
    """Cache per-direction scores only for the current dated report."""
    if "network_stats" not in report:
        groups = defaultdict(list)
        for event in report["events"]:
            side = "out" if event["action"] in ("sent", "given") else "in"
            groups[event["k"], side].append(event)
        report["network_stats"] = {
            key: score(
                events,
                report["weights"],
                date.fromisoformat(report["as_of"]),
                directional=True,
            )
            for key, events in groups.items()
        }
    stats = report["network_stats"]
    for row in report["rank"]:
        out = stats.get((row["k"], "out"), {})
        inc = stats.get((row["k"], "in"), {})
        if (direction != "in" and not out) or (direction != "out" and not inc):
            continue
        selected = (
            [out, inc] if direction == "both" else [out if direction == "out" else inc]
        )
        parts = Counter()
        for side in selected:
            parts.update(side["parts"])
        yield dict(
            k=row["k"],
            name=row.get("name"),
            id=row.get("id"),
            handle=row.get("handle"),
            group=row["group"],
            fan=row["fan"],
            following=row["following"],
            sent=row["sent"],
            given=row["given"],
            received=row["received"],
            receivedLikes=inc.get("total", 0) - row["received"],
            outTotal=out.get("total", 0),
            inTotal=inc.get("total", 0),
            outScore=out.get("score", 0),
            inScore=inc.get("score", 0),
            total=sum(x["total"] for x in selected),
            score=round(sum(x["score"] for x in selected), 2),
            parts={k: round(v, 3) for k, v in parts.items()},
        )


def reconcile_targets(c, rows):
    """Resolve mention-only hints in the analysis copy. Keep all stored evidence intact."""
    resolved = set()
    verified = c.execute("""select distinct i,json_extract(record,'$.parent_tweet_id') from evidence
      where source='automatic' and json_extract(record,'$.parent_evidence')='rendered.reply_to_results'""")
    for i, parent in verified:
        r = rows.get(i)
        p = rows.get(parent)
        if (
            not r
            or not p
            or not p["u"]
            or r["parent"] != parent
            or r["root"]
            or r["conv"] == i
        ):
            continue
        if not r["conflict"] and r["target"] in (None, p["u"]):
            continue
        fields = {
            row[0] for row in c.execute("select field from conflicts where i=?", (i,))
        }
        if fields - {"target", "relationship"} or (
            r["conflict"] and "target" not in fields
        ):
            continue
        for src, data in c.execute(
            "select source,record from evidence where i=?", (i,)
        ):
            item = json.loads(data)
            if item.get("conflict") or item.get("root"):
                break
            if item.get("target_id") or src.endswith(".js"):
                break
            if (
                item.get("parent_tweet_id")
                and item.get("parent_evidence") != "rendered.reply_to_results"
            ):
                break
            if item.get("legacy", {}).get("source") == "archive":
                break
        else:
            r["target"] = p["u"]
            r["conflict"] = 0
            resolved.add(i)
    return resolved


def analyze(c, start="", end="", include=False, today=None):
    today = today or datetime.now(timezone.utc).date()
    w = WEIGHTS | json.loads(setting(c, "weights"))
    users = {
        r["k"]: dict(r)
        for r in c.execute(
            """select users.*,f.active fan,g.active following from users left join follows f on f.k=users.k and f.kind='followers' left join follows g on g.k=users.k and g.kind='following'"""
        )
    }
    identity = c.execute("select k from user_aliases where handle=?", (ME,)).fetchone()
    me = identity[0] if identity else "@" + ME
    rows = {
        r["i"]: dict(r)
        for r in c.execute(
            """select i,u,created,parent,target,conv,quote,root,conflict,source,kind,likes,replies,reposts from tweets
            where u is not null or source is not 'like.js' or parent is not null or conv is not null or created is not null"""
        )
    }
    resolved = reconcile_targets(c, rows)
    graphdata = graph(rows)
    for i in resolved:
        graphdata[i]["targetEvidence"] = "直接上级作者 · 原页面提及仅作线索"
    people = defaultdict(list)
    pairs = defaultdict(list)
    posts = []
    events = []
    coverage = Counter()
    replies = Counter()
    likes = Counter()

    def inrange(d):
        return not (start or end) or d and start <= d[:10] <= (end or "9999")

    def emit(k, action, i, at, source, direct=False):
        if not k or k == me:
            return
        r = rows[i]
        g = graphdata[i]
        e = dict(
            k=k,
            action=action,
            i=i,
            at=at,
            created=r["created"],
            parent=r["parent"],
            quote=r["quote"],
            source=source,
            direct=direct,
            **g,
        )
        events.append(e)
        people[k].append(e)
        return e

    for i, r in rows.items():
        g = graphdata[i]
        coverage[g["status"]] += 1
        if g["status"] in ("CONFLICT", "UNAVAILABLE"):
            continue
        if g["reply"] and r["parent"]:
            replies[r["parent"]] += 1
        if not inrange(r["created"]):
            continue
        a = g["target"]
        p = r["parent"]
        if r["u"] == me and a:
            emit(
                a,
                "sent",
                i,
                r["created"],
                r["source"],
                bool(p and p == g["root"] and a == g["owner"]),
            )
        elif a == me:
            parent = graphdata.get(p, {})
            emit(
                r["u"],
                "onRoot"
                if p and p == parent.get("root")
                else "onComment"
                if parent.get("reply")
                else "onUnknown",
                i,
                r["created"],
                r["source"],
            )
    for i, b, at, src, observed in c.execute("select * from likes"):
        if i not in rows:
            continue
        r = rows[i]
        g = graphdata[i]
        likes[i] += 1
        if g["status"] in ("CONFLICT", "UNAVAILABLE") or not inrange(
            at or r["created"]
        ):
            continue
        if b == me:
            e = emit(r["u"], "given", i, at, src)
            if e:
                e["observed"] = observed
        elif r["u"] == me:
            action = (
                "main"
                if i == g["root"]
                else (
                    "inside"
                    if g["owner"] == me
                    else "outside"
                    if g["owner"]
                    else "partial"
                )
                if g["reply"]
                else "unknown"
            )
            e = emit(b, action, i, at, src)
            if e:
                e["observed"] = observed
            a = g["target"]
            if (
                e
                and a
                and a not in (b, me)
                and (
                    action == "outside"
                    and (include or g["status"] == "CONFIRMED")
                    or action == "partial"
                    and include
                )
            ):
                pairs[b, a].append(e)
    for i, r in rows.items():
        if not inrange(r["created"]):
            continue
        g = graphdata[i]
        kind = (
            "冲突"
            if g["status"] == "CONFLICT"
            else "主帖"
            if i == g["root"]
            else "评论"
            if g["reply"]
            else "待确认"
        )
        posts.append(
            dict(**(r | g), type=kind, knownLikes=likes[i], knownReplies=replies[i])
        )
    rank = {}
    for k, u in users.items():
        if k == me:
            continue
        stat = score(people[k], w, today)
        if stat["total"] and all(
            e["action"] in ("unknown", "onUnknown", "partial") for e in people[k]
        ):
            stat["label"] = "待进一步确认"
        rank[k] = u | stat | {"group": u["label"]}
    hits = []
    for (b, a), ev in pairs.items():
        stat = rank[b]
        days = {e["created"][:10] for e in ev if e["created"]}
        roots = {e["root"] for e in ev if e["root"]}
        hits.append(
            dict(
                k=b,
                name=stat["name"],
                id=stat["id"],
                target=a,
                fan=stat["fan"],
                main=stat["main"],
                comments=stat["comments"],
                n=len(ev),
                unique=len({e["i"] for e in ev}),
                threads=len(roots),
                days=len(days),
                streak=streak(days),
                concentration=round(len(ev) / stat["comments"], 3),
                ratio=round(stat["main"] / (stat["main"] + stat["comments"]), 3),
                coverage=round(
                    sum(e["status"] == "CONFIRMED" for e in ev) / len(ev), 3
                ),
                ids=[e["i"] for e in ev],
            )
        )
    return dict(
        me=me,
        placeholders=c.execute("select count(*) from tweets").fetchone()[0] - len(rows),
        coverage=dict(coverage),
        weights=w,
        as_of=today.isoformat(),
        users=users,
        rank=sorted(rank.values(), key=lambda x: -x["score"]),
        posts=posts,
        events=events,
        pairs=sorted(hits, key=lambda x: -x["n"]),
    )
