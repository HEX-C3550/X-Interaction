import json
import os
import re
import threading
import time
import traceback
from collections import deque
from pathlib import Path

from .store import ROOT, now

DEBUG = Path(os.getenv("X5_DEBUG", ROOT / "debug"))
lock = threading.RLock()
recent = deque(maxlen=150)
state = dict(
    version="5.13.0",
    browser_mode="chrome_extension",
    backend_running=False,
    database_connected=False,
    current_page=None,
    pending_records=None,
    last_error=None,
    last_database_commit=None,
    auxiliary="off",
)


def write(name, obj):
    with lock:
        DEBUG.mkdir(exist_ok=True, parents=True)
        p = DEBUG / name
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), "utf8")
        tmp.replace(p)


def log(event, **fields):
    with lock:
        DEBUG.mkdir(exist_ok=True, parents=True)
        row = dict(time=now(), event=event, **fields)
        recent.append(row)
        for file in (
            ["live", "errors"]
            if event
            in (
                "error",
                "DOM_PARSE_FAILED",
                "SERVER_HTTP_429",
                "NETWORK_ERROR",
                "AUTH_REQUIRED",
                "PAGE_UNAVAILABLE",
            )
            else ["live"]
        ):
            p = DEBUG / (file + ".jsonl")
            if file == "errors":
                state["last_error"] = (
                    event + ": " + str(fields.get("reason", fields.get("kind", "")))
                )
            if p.exists() and p.stat().st_size > 5000000:
                p.replace(p.with_suffix(".previous"))
            with p.open("a", encoding="utf8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


def error(e, where):
    log(
        "error",
        kind=type(e).__name__,
        reason=getattr(e, "sqlite_errorname", type(e).__name__),
        where=where,
        frames=[
            f"{Path(f.filename).name}:{f.lineno}:{f.name}"
            for f in traceback.extract_tb(e.__traceback__)[-10:]
        ],
        page=state["current_page"],
        parser=where,
        retry=where == "sync",
        saved=False,
    )


def sample(html):
    folder = DEBUG / "dom-structure"
    folder.mkdir(exist_ok=True, parents=True)
    allowed = r'</?(?:article|div|span|a|time|section|img|button|ul|li)(?: (?:role|data-testid|data-path|datetime)="(?:tweet|tweetText|UserCell|User-Name|cellInnerDiv|reply|like|retweet|article|link|group|listitem|button|notification|region|quoteTweet|redacted|status|other)")*>'
    clean = "".join(re.findall(allowed, html[:10000]))
    (folder / f"{int(time.time()) % 100}.html").write_text(clean, "utf8")
