import json
import threading
from urllib.parse import urlparse

from debug32 import PROBE
from passive import operation
from session import Session, acquire, temporary

from . import diagnostics as diag
from . import social
from .auto import Automatic
from .roster import Roster
from .store import ME, OLD, ROOT, setting

SCRIPT = (
    """() => {
"""
    + (ROOT / "extension/parser.js").read_text("utf8")
    + ";\n"
    + (ROOT / "extension/relations.js").read_text("utf8")
    + """
const r=XParse.route(location.pathname)
if(!r)return {page:'ignored',records:[]}
return {page:r.page,records:[...document.querySelectorAll(XParse.selector)].filter(e=>!e.closest('nav,aside,[data-testid=DMDrawer],[data-testid=sidebarColumn]')).map(e=>XParse.attachParent(e,XParse.parse(e,r),XRelation)).filter(Boolean)}
}"""
)


class Monitor:
    def __init__(self, svc):
        self.service = svc
        self.guard = threading.Lock()
        self.thread = None
        self.done = threading.Event()
        self.review_stop = threading.Event()
        self.request = None
        self.active_options = None
        self.busy = False

    def pause_job(self, kind):
        with self.guard:
            opts = self.request or self.active_options
            if not opts or "social" in opts:
                return False
            if kind != ("roster" if "roster" in opts else "automatic"):
                return False
            opts["pause_requested"] = True
            return True

    def start(self, opts=None):
        with self.guard:
            if opts:
                if (
                    self.busy
                    or self.request
                    or (self.done.is_set() and self.thread and self.thread.is_alive())
                ):
                    return False
                self.request = opts
                if "social" in opts:
                    if opts["social"] == "review":
                        self.review_stop.clear()
                        social.progress(len(opts["items"]), action=opts["action"])
                    social.state("queued")
                elif "roster" not in opts:
                    diag.state["automatic"] = dict(
                        **{k: v for k, v in opts.items() if k != "handle"},
                        state="queued",
                    )
            if self.thread and self.thread.is_alive():
                return True
            if opts and ("roster" in opts or opts.get("background")):
                opts["own_window"] = True
            self.done.clear()
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()
            return True

    def stop(self):
        self.done.set()
        self.review_stop.set()
        self.finish_review("stopped")
        self.request = None
        if self.thread:
            self.thread.join(35)

    def finish_review(self, phase):
        review = diag.state.get("unfollowReview", {})
        if review.get("phase") == "active":
            diag.state["unfollowReview"] = dict(review, phase=phase)

    def status(self, code, **kw):
        if code != diag.state["auxiliary"] or kw:
            diag.log(code, **kw)
        diag.state["auxiliary"] = code

    def run(self):
        browser = Session()
        try:
            with acquire(OLD / "session.lock"):
                try:
                    self.status("PAGE_LOADING")
                    minimized = bool(self.request and self.request.get("background"))
                    page = browser.page(
                        OLD / "profile",
                        lambda msg: None,
                        self.done.is_set,
                        minimized=minimized,
                    )

                    def response(res):
                        url = urlparse(res.url)
                        if (
                            not self.busy
                            and url.hostname in ("x.com", "api.x.com")
                            and res.status == 429
                        ):
                            diag.log(
                                "SERVER_HTTP_429",
                                operation=operation(url.path),
                                resource=res.request.resource_type,
                                automation="passive",
                            )

                    page.on("response", response)
                    previous = None
                    while not self.done.is_set() and not page.is_closed():
                        with self.guard:
                            opts = self.request
                            self.active_options = opts
                            self.request = None
                            self.busy = bool(opts)
                        if opts:
                            self.status("automatic")
                            try:
                                if opts.get("mode") in (
                                    "account",
                                    "parents",
                                    "profiles",
                                    "favorites",
                                ):
                                    # Don't pass the last third-party thread to the passive observer.
                                    tab = browser.ctx.new_page()
                                    try:
                                        Automatic(self.service, self.done, opts).run(
                                            tab
                                        )
                                    finally:
                                        state = diag.state.get("automatic", {}).get(
                                            "state"
                                        )
                                        keep = state == "AUTH_REQUIRED" or (
                                            opts.get("mode") == "favorites"
                                            and state
                                            in {
                                                "FAVORITES_EMPTY",
                                                "FAVORITES_REDIRECT",
                                                "PAGE_UNAVAILABLE",
                                                "PAGE_LOADING",
                                                "NETWORK_ERROR",
                                            }
                                        )
                                        if not tab.is_closed() and not keep:
                                            tab.close()
                                elif "roster" in opts:
                                    tab = browser.ctx.new_page()
                                    try:
                                        Roster(self.service, self.done, opts).run(tab)
                                    finally:
                                        if (
                                            not tab.is_closed()
                                            and diag.state.get("roster", {}).get(
                                                "state"
                                            )
                                            != "AUTH_REQUIRED"
                                        ):
                                            tab.close()
                                    # Leave pre-existing windows, login prompts and user tabs open.
                                    if (
                                        opts.get("own_window")
                                        and page.url == "about:blank"
                                        and browser.ctx
                                        and browser.ctx.pages == [page]
                                    ):
                                        self.done.set()
                                elif "social" in opts:
                                    try:
                                        if opts["social"] == "review":
                                            social.run_review(
                                                browser.ctx,
                                                opts,
                                                self.service,
                                                self.review_stop,
                                            )
                                        else:
                                            social.prepare(
                                                browser.ctx.new_page(),
                                                opts,
                                                self.service,
                                                self.done,
                                            )
                                    except Exception as exc:
                                        diag.error(exc, "social")
                                        social.state("manual")
                                    if (
                                        opts.get("background")
                                        and opts.get("own_window")
                                        and page.url == "about:blank"
                                        and browser.ctx
                                        and browser.ctx.pages == [page]
                                    ):
                                        self.done.set()
                                else:
                                    Automatic(self.service, self.done, opts).run(page)
                            finally:
                                with self.guard:
                                    self.active_options = None
                                    self.busy = False
                            previous = None
                            continue
                        page.wait_for_timeout(900)
                        url = page.url
                        if url == "about:blank":
                            self.status("idle")
                            continue
                        if urlparse(url).hostname != "x.com":
                            self.status("PAGE_UNAVAILABLE")
                            continue
                        with self.service.lock:
                            if setting(self.service.c, "task") != "running":
                                self.status("paused")
                                continue
                        try:
                            snap = page.evaluate(PROBE)
                            if (
                                snap["login"]
                                or snap["challenge"]
                                or {u for _, u in snap["evidence"]} != {ME}
                            ):
                                self.status("AUTH_REQUIRED")
                                continue
                            payload = page.evaluate(SCRIPT)
                            if page.url != url:
                                continue
                            if not payload["records"]:
                                self.status("PAGE_LOADING")
                                continue
                            sig = json.dumps(
                                [
                                    {k: v for k, v in r.items() if k != "observed_at"}
                                    for r in payload["records"]
                                ],
                                sort_keys=True,
                            )
                            if sig == previous:
                                self.status("DATA_ALREADY_AVAILABLE")
                                continue
                            for n in range(0, len(payload["records"]), 100):
                                self.service.sync(
                                    dict(
                                        page=payload["page"],
                                        records=payload["records"][n : n + 100],
                                    ),
                                    "playwright",
                                )
                            previous = sig
                            self.status("observing")
                        except Exception as e:
                            if not temporary(e):
                                raise
                finally:
                    browser.close()
        except Exception as e:
            diag.error(e, "playwright")
            self.finish_review("interrupted")
            if self.request and "social" in self.request:
                social.state("unavailable")
            elif self.request and "roster" in self.request:
                diag.state["roster"] = {"state": "PAGE_UNAVAILABLE"}
            elif self.request:
                diag.state["automatic"] = {"state": "PAGE_UNAVAILABLE"}
            self.request = None
            self.status("PAGE_UNAVAILABLE")
            return
        self.finish_review("stopped")
        self.status("off")
