"""Read the two signed-in lists. Partial scans can only add relationships."""

import json
import time
from urllib.parse import urlparse

from debug32 import PROBE
from indexer import uid, user
from pacing import Cooldown
from session import same_route

from . import diagnostics as diag
from . import store as db
from .auto import Automatic, Halt

KINDS = ("followers", "following")
READ = (
    "async ([kind,cached])=>{\n"
    + "\n".join(
        (db.ROOT / "extension" / f).read_text("utf8")
        for f in ("parser.js", "roster.js")
    )
    + "\nreturn readRoster(kind,cached,true)}"
)
COUNTS = r"""()=>{const out={}
 for(const a of document.querySelectorAll('main a[href],[data-testid=primaryColumn] a[href]')){
  const m=a.pathname.match(/^\/xlocal_owner\/(verified_followers|followers|following)\/?$/i)
  if(!m||a.closest('article,aside,nav,li'))continue
  const n=a.innerText.trim().match(/^(\d{1,3}(?:,\d{3})+|\d+)(?:\s|$)/)
  if(n)out[m[1]==='following'?'following':'followers']=Number(n[1].replaceAll(',',''))
 }
 return out}"""


def get(c, key, default):
    r = c.execute("select v from settings where k=?", ("roster_" + key,)).fetchone()
    return json.loads(r[0]) if r else default


def put(c, key, value):
    c.execute(
        "insert or replace into settings values(?,?)",
        ("roster_" + key, json.dumps(value)),
    )


def schedule(s, monitor, force=False):
    with s.lock:
        c = s.c
        enabled = get(c, "daily", False)
        due = get(c, "due", 0)
        diag.state.update(rosterDaily=enabled, rosterDue=due)
        if "roster" not in diag.state:
            diag.state["roster"] = get(c, "last", {})
        if not force and (not enabled or time.time() < due):
            return False
        if db.setting(c, "task") != "running":
            return False
        if not monitor.start({"roster": True}):
            return False
        with c:
            put(c, "due", time.time() + 86400)
        diag.state["roster"] = {"state": "queued"}
        return True


def merge(c, kind, rows, stats):
    for r in rows:
        k, h = uid(r.get("id")), user(r.get("handle"))
        if not k or not h or h == db.ME:
            continue
        row = c.execute(
            "select handle,name,avatar from users where k=?", (k,)
        ).fetchone()
        alias = c.execute("select k from user_aliases where handle=?", (h,)).fetchone()
        if alias and alias[0] not in ("@" + h, k):
            # A recycled handle must never merge two numeric identities.
            h = None
            stats["conflicts"] += 1
        name = r.get("name") or None
        image = r.get("image")
        avatar = r.get("avatar") if image else None
        if not row or image or (h and h != row[0]) or (name and name != row[1]):
            db.person(c, h, k, name, avatar, image)
            stats["images"] += int(bool(image))
            stats["names"] += int(bool(name) and (not row or not row[1]))
        if not c.execute(
            "select 1 from follows where kind=? and k=? and active=1", (kind, k)
        ).fetchone():
            db.follow(c, kind, k, 1, "roster")
            stats[kind + "New"] += 1


def reconcile(c, kind, ids, before, after, ended, started):
    if not ended or not ids or before != after or len(ids) != before:
        return False
    for k, at in c.execute(
        "select k,at from follows where kind=? and active=1", (kind,)
    ).fetchall():
        if uid(k) and k not in ids and at < started:
            db.follow(c, kind, k, 0, "roster-complete")
    return True


class Roster(Automatic):
    def publish(self, state):
        self.progress["state"] = state
        diag.state["roster"] = self.progress.copy()

    def response(self, r):
        url = urlparse(r.url)
        if url.hostname not in ("x.com", "api.x.com"):
            return
        if r.status == 429:
            self.throttle(r.headers, "roster")
        if r.status in (401, 403) and r.request.resource_type == "document":
            self.blocked = "AUTH_REQUIRED"

    def verify(self, page, url):
        self.guard()
        if not same_route(page.url, url):
            raise Halt(
                "AUTH_REQUIRED"
                if "/login" in page.url or "/i/flow" in page.url
                else "PAGE_UNAVAILABLE"
            )
        snap = page.evaluate(PROBE)
        if (
            snap["challenge"]
            or snap["login"]
            or {h for _, h in snap["evidence"]} != {db.ME}
        ):
            raise Halt("AUTH_REQUIRED")

    def visit(self, page, kind):
        self.guard()
        url = "https://x.com/" + db.ME + ("/" + kind if kind else "")
        self.publish(kind or "checking")
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        for _ in range(12):
            self.wait(page, 500)
            if same_route(page.url, url) and page.evaluate(PROBE)["evidence"]:
                break
        self.verify(page, url)
        return url

    def counts(self, page):
        url = self.visit(page, "")
        for _ in range(8):
            self.wait(page, 500)
            self.verify(page, url)
            counts = page.evaluate(COUNTS)
            if len(counts) == 2:
                return counts
        return {}

    def scan_list(self, page, kind, cache):
        url = self.visit(page, kind)
        seen = set()
        idle = 0
        batch = []
        ended = False
        try:
            for _ in range(250):
                self.wait(page, 1100)
                self.verify(page, url)
                frame = page.evaluate(READ, [kind, cache])
                self.verify(page, url)
                count = len(seen)
                for r in frame["rows"]:
                    k = uid(r["id"])
                    if not k or k in seen:
                        continue
                    seen.add(k)
                    batch.append(r)
                    if r.get("image"):
                        cache[k] = r["avatar"]
                self.progress[kind] = len(seen)
                self.publish(kind)
                if len(batch) >= 80:
                    self.save(kind, batch)
                idle = idle + 1 if count == len(seen) and not frame["moved"] else 0
                if idle >= 5 and not frame.get("busy"):
                    ended = bool(seen)
                    break
                if idle >= 12:
                    break
        finally:
            self.save(kind, batch)
        return seen, ended

    def save(self, kind, batch):
        if not batch:
            return
        with self.s.lock:
            with self.s.c:
                merge(self.s.c, kind, batch, self.progress)
            self.s.changed()
        batch.clear()

    def run(self, page):
        self.scope = "roster"
        self.progress = dict(
            names=0,
            images=0,
            conflicts=0,
            followers=0,
            following=0,
            followersNew=0,
            followingNew=0,
            started=db.now(),
        )
        self.cool = Cooldown(db.OLD, scope=self.scope)
        page.on("response", self.response)
        try:
            if self.cool.clock() < self.cool.until:
                self.progress["retry_after"] = self.cool.until
                raise Halt("LOCAL_COOLDOWN")
            page.set_viewport_size({"width": 1280, "height": 1650})
            with self.s.lock:
                cache = dict(
                    self.s.c.execute(
                        "select k,avatar from users join user_avatars using(k) where avatar is not null"
                    )
                )
            before = self.counts(page)
            self.progress["expected"] = before
            scans = {kind: self.scan_list(page, kind, cache) for kind in KINDS}
            after = self.counts(page)
            self.guard()
            with self.s.lock:
                c = self.s.c
                with c:
                    for kind, (ids, ended) in scans.items():
                        changes = c.total_changes
                        self.progress[kind + "Full"] = reconcile(
                            c,
                            kind,
                            ids,
                            before.get(kind),
                            after.get(kind),
                            ended,
                            self.progress["started"],
                        )
                        self.progress[kind + "Left"] = (c.total_changes - changes) // 2
                self.s.changed()
            self.publish(
                "finished"
                if all(self.progress[k + "Full"] for k in KINDS)
                else "partial"
            )
        except Halt as e:
            self.publish(str(e))
        except Exception as e:
            diag.error(e, "roster")
            self.publish(self.blocked or "NETWORK_ERROR")
        finally:
            page.remove_listener("response", self.response)
            self.progress["at"] = db.now()
            with self.s.lock, self.s.c:
                put(self.s.c, "last", self.progress)
            self.publish(self.progress["state"])
            diag.log("roster.end", **self.progress)
