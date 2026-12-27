import threading
import time
from collections import Counter

from indexer import uid, user

from . import diagnostics as diag
from . import fresh, like_tools
from . import store as db
from .analytics import analyze, network_rows

PAGES = "home profile with_replies status likes favorites followers following notifications ignored AUTH_REQUIRED idle".split()
STRATEGIES = "profile article role testid time permalink text aria container".split()


class Service:
    def __init__(self, folder=db.DATA):
        self.folder = folder
        self.c = db.connect(folder)
        fresh.backfill(self.c)
        self.lock = threading.RLock()
        self.liker_claims = {}
        self.last = 0
        self.revision = 0
        self.cached = None
        self.changed(False)

    def reserve_likers(self, i, seconds=None):
        # Caller holds the service lock. Extension visits expire even if Chrome exits.
        now = time.monotonic()
        self.liker_claims = {k: v for k, v in self.liker_claims.items() if v > now}
        if i in self.liker_claims:
            return False
        self.liker_claims[i] = now + seconds if seconds else float("inf")
        return True

    def release_likers(self, i):
        with self.lock:
            self.liker_claims.pop(i, None)

    def changed(self, commit=True):
        self.cached = None
        self.revision += 1
        c = self.c
        diag.state.update(
            total_posts=c.execute("select count(*) from tweets").fetchone()[0],
            current_task=db.setting(c, "task"),
            revision=self.revision,
            database_connected=True,
        )
        if commit:
            diag.state["last_database_commit"] = db.now()
            diag.log("database.commit", revision=self.revision)

    def report(self, start, end, partial):
        key = (start, end, partial, db.now()[:10])
        if self.cached and self.cached[0] == key:
            return self.cached[1]
        t = time.monotonic()
        a = analyze(self.c, start, end, partial)
        diag.write(
            "performance.json",
            dict(
                analysis_ms=round((time.monotonic() - t) * 1000),
                posts=len(a["posts"]),
                events=len(a["events"]),
                time=db.now(),
            ),
        )
        self.cached = key, a
        return a

    def status(self):
        with self.lock:
            diag.state.update(
                extension_connected=time.monotonic() - self.last < 75
                and bool(self.last)
            )
            diag.write("status.json", diag.state)
            return diag.state.copy()

    def sync(self, payload, src="extension"):
        with self.lock:
            c = self.c
            rows = payload.get("records", [])
            if len(rows) > 200:
                raise ValueError("批次过大")
            page = payload.get("page")
            if page not in PAGES:
                page = "ignored"
            if src == "extension":
                if not self.last or time.monotonic() - self.last > 75:
                    diag.log("extension.connected")
                self.last = time.monotonic()
                if diag.state["current_page"] != page:
                    diag.log("page.changed", page=page)
                diag.state.update(
                    current_page=page, pending_records=int(payload.get("pending", 0))
                )
            task = db.setting(c, "task")
            if task != "running" or not rows:
                return dict(ack=False, task=task)
            stats = Counter()
            before = c.total_changes
            with c:
                for r in rows:
                    p = r.get("page", page)
                    if p not in PAGES:
                        p = "ignored"
                    for k, v in r.get("stats", {}).items():
                        if k in STRATEGIES:
                            c.execute(
                                "insert into parser_stats values(?,?,?,?) on conflict(page,strategy) do update set ok=ok+excluded.ok,failed=failed+excluded.failed",
                                (p, k, int(bool(v)), int(not v)),
                            )
                    kind = r["type"]
                    if kind == "failure":
                        diag.sample(r["sample"])
                        diag.log(
                            "DOM_PARSE_FAILED",
                            page=p,
                            parser="permalink",
                            reason="NO_RELIABLE_ID",
                            retry=True,
                            saved=False,
                        )
                        continue
                    if p == "favorites":
                        if kind == "tweet":
                            me = db.person(c, db.ME)
                            stats["favorites.scanned"] += 1
                            stats["given.added"] += like_tools.save_given(c, me, [r])
                            stats["favorites.matched"] += like_tools.match_profile(
                                c, me, None, [r]
                            )
                        continue
                    if kind == "tweet":
                        stats["tweet.detected"] += 1
                        old = db.post(c, r, src)
                        if r.get("liked_by_me") is True and p in (
                            "home",
                            "profile",
                            "status",
                            "with_replies",
                            "notifications",
                        ):
                            stats["given.added"] += like_tools.save_given(
                                c, db.person(c, db.ME), [r]
                            )
                        if (
                            src == "extension"
                            and user(r.get("author_handle")) == db.ME
                            and r.get("like_count") is not None
                        ):
                            fresh.observed(c, uid(r.get("tweet_id")))
                        stats["tweet.parsed"] += 1
                        stats["database.update" if old else "database.insert"] += 1
                        if old:
                            stats["tweet.duplicate"] += 1
                        if r.get("reply_target") or r.get("parent_tweet_id"):
                            stats["reply.detected"] += 1
                            stats[
                                "reply.confirmed"
                                if r.get("parent_tweet_id") and r.get("reply_target")
                                else "reply.unresolved"
                            ] += 1
                    else:
                        notification = (
                            kind == "likes"
                            and p == "notifications"
                            and src == "extension"
                            and "notification_owner" in r
                        )
                        if notification:
                            i = uid(r.get("tweet_id"))
                            if (
                                not i
                                or r.get("notification_owner") != db.ME
                                or user(r.get("author_handle")) in ("", db.ME)
                            ):
                                continue
                            me = db.person(c, db.ME)
                            target = c.execute(
                                "select u,conflict from tweets where i=?", (i,)
                            ).fetchone()
                            if target and (
                                target["conflict"] or target["u"] not in (None, me)
                            ):
                                continue
                            if not target or target["u"] is None:
                                db.post(
                                    c,
                                    dict(
                                        tweet_id=i,
                                        author_handle=db.ME,
                                        post_type="reply"
                                        if r.get("notification_reply") is True
                                        else None,
                                    ),
                                    "notification",
                                )
                        k = db.person(
                            c,
                            r.get("author_handle"),
                            r.get("author_id"),
                            r.get("display_name"),
                            r.get("avatar_url"),
                            r.get("image"),
                        )
                        if kind == "likes":
                            if notification:
                                if k == me:
                                    continue
                                db.like(c, i, k, "notification")
                            else:
                                db.like(
                                    c, uid(r["tweet_id"]), k, src, r.get("liked_at")
                                )
                            stats["likes.detected"] += 1
                        else:
                            db.follow(c, kind, k, 1, src)
            if stats["favorites.scanned"] or stats["given.added"]:
                diag.state["manualFavorites"] = dict(
                    added=diag.state.get("manualFavorites", {}).get("added", 0)
                    + stats["given.added"],
                    scanned=diag.state.get("manualFavorites", {}).get("scanned", 0)
                    + stats["favorites.scanned"],
                    matched=diag.state.get("manualFavorites", {}).get("matched", 0)
                    + stats["favorites.matched"],
                    at=db.now(),
                )
            diag.log("dom.updated", count=len(rows), source=src, page=page)
            for k, v in stats.items():
                diag.log(k, count=v)
            if c.total_changes != before:
                self.changed()
            if src == "extension":
                diag.state["pending_records"] = max(
                    0, diag.state["pending_records"] - len(rows)
                )
            return dict(ack=True, task=task)


ACCOUNT_FIELDS = ("group", "label", "fan", "following")


def filter_accounts(rows, choices):
    # Counts for each menu respect every other column, across all pages.
    counts = {key: Counter() for key in ACCOUNT_FIELDS}
    matched = []
    for row in rows:
        values = {key: row[key] for key in ("group", "label")}
        for key in ("fan", "following"):
            values[key] = {1: "是", 0: "否", None: "未知"}[row[key]]
        excluded = [
            key for key, allowed in choices.items() if values[key] not in allowed
        ]
        if not excluded:
            matched.append(row)
        for key, value in values.items():
            counts[key].setdefault(value, 0)
            if not excluded or excluded == [key]:
                counts[key][value] += 1
    return matched, counts


def removal_candidate(x):
    return x["fan"] == 1 and (
        x["group"] == "移除候选"
        or (x["group"] == "日常推友" and x["label"] == "长期未观察到互动")
    )


def select(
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
    choices=None,
    direction=None,
):
    me = a["me"]
    users = a["users"]
    if view in ("rank", "mutual", "fans", "remove", "network"):
        data = a["rank"]
        if view == "network":
            if direction:
                data = list(network_rows(a, direction))
                sort = sort or "score"
            else:
                data = [x for x in data if x["total"] > 0]
        if view == "mutual":
            data = [x for x in data if x["sent"] and x["received"]]
        if view == "fans":
            data = [
                x
                for x in data
                if x["fan"] is not None
                or x["following"] is not None
                or x["group"] != "未分类"
            ]
        if view == "remove":
            data = [x for x in data if removal_candidate(x)]
    elif view == "pairs":
        data = [
            x
            for x in a["pairs"]
            if x["n"] >= minimum
            and x["main"] <= maximum
            and x["threads"] >= roots
            and x["streak"] >= run
            and x["concentration"] >= focus
        ]
    elif view == "likes":
        data = [
            x
            for x in a["events"]
            if x["action"] not in ("sent", "onRoot", "onComment", "onUnknown")
        ]
    elif view == "chains":
        own = {
            p["i"]
            for p in a["posts"]
            if p["u"] == me and p["status"] not in ("CONFLICT", "UNAVAILABLE")
        }
        middle = {
            e["i"]: e
            for e in a["events"]
            if e["action"] in ("onRoot", "onComment", "onUnknown")
            and e["parent"] in own
        }
        data = []
        for reply in a["events"]:
            mid = middle.get(reply["parent"])
            if reply["action"] == "sent" and mid and mid["k"] == reply["k"]:
                data.append(
                    dict(
                        k=mid["k"],
                        name=users[mid["k"]]["name"],
                        firstPost=mid["parent"],
                        i=mid["i"],
                        myReply=reply["i"],
                        at=mid["at"],
                        sentAt=reply["at"],
                        status=mid["status"],
                    )
                )
    elif view in ("incoming", "outgoing"):
        data = [
            x
            for x in a["events"]
            if (
                x["action"] == "sent"
                if view == "outgoing"
                else x["action"] in ("onRoot", "onComment", "onUnknown")
            )
        ]
    elif view == "events":
        data = a["events"]
    else:
        data = a["posts"]
        if view == "others":
            data = [x for x in data if x["u"] and x["u"] != me]
        if view in ("main", "comments"):
            data = [
                x
                for x in data
                if x["u"] == me and x["type"] == ("主帖" if view == "main" else "评论")
            ]

    def matches(x):
        k = x.get("k", x.get("u"))
        u = users.get(k, {})
        if fan and not x.get("fan", u.get("fan")) or group and group != u.get("label"):
            return False
        if (
            q in ("CONFLICT", "CONFIRMED", "PARTIAL", "UNKNOWN", "UNAVAILABLE")
            and "status" in x
        ):
            return x["status"] == q
        return (
            not q
            or q.lower().lstrip("@")
            in " ".join(
                str(v)
                for v in [
                    *x.values(),
                    u.get("name"),
                    u.get("handle"),
                    u.get("note"),
                    users.get(x.get("target"), {}).get("handle"),
                ]
            ).lower()
        )

    if q or fan or group:
        data = list(filter(matches, data))
    extra = {}
    if choices is not None:
        data, extra["facets"] = filter_accounts(data, choices)
    if sort and sort not in ("ids", "parts"):
        data = sorted(
            data, key=lambda x: (x.get(sort) is not None, x.get(sort)), reverse=desc
        )
    if view == "network":
        metric = "total" if sort == "total" else "score"
        extra["peak"] = max((row[metric] for row in data), default=0)
    if view == "fans" and limit:
        # Select the same filtered snapshot as the visible page, without extra lookups.
        extra["matchedKeys"] = [row["k"] for row in data]
    return dict(
        total=len(data), rows=data[offset : offset + limit] if limit else data, **extra
    )
