"""Offline release smoke test. Never opens a real profile or connects to X."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import launcher


def smoke():
    for value in ["", "a-b", "../user", "@@owner", "name!", "z" * 16]:
        try:
            launcher.validate(value)
        except ValueError:
            continue
        raise AssertionError("Invalid handle accepted")
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / "local"
        app = local / "app"
        with patch.object(launcher, "LOCAL", local), patch.object(launcher, "APP", app):
            with patch("builtins.input", side_effect=["@Demo_Account", "YES"]):
                assert launcher.configure() == "demo_account"
            assert launcher.configure() == "demo_account"
            for name in (
                "backend/store.py",
                "backend/schema.sql",
                "backend/roster.py",
                "frontend/index.html",
                "frontend/app.js",
                "extension/parser.js",
                "extension/worker.js",
                "extension/content.js",
                "extension/fresh.js",
            ):
                data = (app / name).read_text("utf8").lower()
                assert "demo_account" in data and "xlocal_owner" not in data, name
            env = {k: v for k, v in os.environ.items() if not k.startswith("X5_")}
            subprocess.run(
                [sys.executable, "-X", "utf8", "-c", CHECK],
                check=True,
                cwd=app,
                env=env,
            )
            (local / "owner.txt").write_text("another_user", "utf8")
            try:
                launcher.configure()
            except ValueError:
                return
            raise AssertionError("Owner changed on an existing database")


CHECK = r"""
from pathlib import Path
from fastapi.testclient import TestClient
from backend import main,store
import json
folder=Path("example")
folder.mkdir()
def account(name):
    (folder/"account.js").write_text('window.YTD.account.part0 = '+json.dumps([{"account":{"username":name,"accountId":"81"}}]),"utf8")
with TestClient(main.app,base_url="http://"+main.HOST) as client:
    assert client.get("/").status_code==200
    assert client.get("/api/settings",headers={"Origin":"https://example.invalid"}).status_code==403
    assert client.post("/sync",json={}).status_code==403
    assert client.post("/api/action",json={"op":"backup"}).status_code==403
    token=client.get("/api/settings").json()["token"]
    h={"X-Pair":token,"X-Owner":"other"}
    assert client.post("/sync",headers=h,json={}).status_code==403
    h["X-Owner"]="demo_account"
    assert client.post("/sync",headers=h,json={"page":"idle","records":[]}).json()["task"]=="paused"
    (folder/"tweets.js").write_text('window.YTD.tweets.part0 = '+json.dumps([{"tweet":{"id_str":"101","in_reply_to_user_id_str":"82","in_reply_to_screen_name":"friend","in_reply_to_status_id_str":"100"}}]),"utf8")
    def attempt(path):
        return client.post("/api/action",headers={"X-Local":"1"},json={"op":"import","path":str(path.resolve())})
    assert attempt(folder).status_code==400
    account("wrong_user")
    assert attempt(folder).status_code==400
    assert attempt(folder/"tweets.js").status_code==400
    assert main.s.c.execute("select count(*) from tweets").fetchone()[0]==0
    account("demo_account")
    res=client.post("/api/action",headers={"X-Local":"1"},json={"op":"import","path":str(folder.resolve())})
    assert res.status_code==200,res.status_code
    graph=client.get("/api/table?view=network&direction=out").json()
    assert graph["total"]==1 and graph["rows"][0]["sent"]==1
    assert client.get("/api/table?view=network&direction=both").json()["total"]==0
    store.check(main.s.c)
"""


if __name__ == "__main__":
    smoke()
    print("Public package checks passed")
