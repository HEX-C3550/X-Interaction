import os
import sys
import threading
import time
import webbrowser
from contextlib import closing

from . import diagnostics as diag
from . import store as db


def main():
    cmd = sys.argv[1]
    stop = db.DATA / "stop.flag"
    if cmd == "stop":
        if db.DATA.exists():
            stop.touch()
        return
    if cmd in ("start", "dev"):
        import uvicorn

        db.DATA.mkdir(exist_ok=True, parents=True)
        stop.unlink(missing_ok=True)
        if cmd == "dev":
            os.environ["X5_DEV"] = "1"
        server = uvicorn.Server(
            uvicorn.Config(
                "backend.main:app",
                host="127.0.0.1",
                port=8765,
                access_log=False,
                timeout_graceful_shutdown=4,
            )
        )

        def watch():
            stamp = max(f.stat().st_mtime for f in (db.ROOT / "backend").glob("*.py"))
            while not server.started and not server.should_exit:
                time.sleep(0.2)
            if not os.getenv("X5_NO_OPEN"):
                webbrowser.open("http://127.0.0.1:8765")
            while not server.should_exit:
                if stop.exists():
                    server.should_exit = True
                if cmd == "dev" and any(
                    f.stat().st_mtime > stamp
                    for f in (db.ROOT / "backend").glob("*.py")
                ):
                    os.environ["X5_RELOAD"] = "1"
                    server.should_exit = True
                time.sleep(0.5)

        threading.Thread(target=watch, daemon=True).start()
        server.run()
        if os.environ.pop("X5_RELOAD", None):
            os.environ["X5_NO_OPEN"] = "1"
            os.execv(sys.executable, [sys.executable, "-m", "backend.cli", "dev"])
        return
    with closing(db.connect()) as c:
        if cmd == "backup":
            print(db.backup(c, db.DATA))
            return
        db.check(c)
        print("integrity_check OK", db.counts(c))
        if cmd == "diagnose":
            for file in ["status.json", "performance.json", "errors.jsonl"]:
                p = diag.DEBUG / file
                if p.exists():
                    print(file, *p.read_text("utf8").splitlines()[-25:], sep="\n")


if __name__ == "__main__":
    main()
