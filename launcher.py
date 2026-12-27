"""Generate an account-specific runtime outside the tracked source tree."""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / "local"
APP = LOCAL / "app"
SOURCE = ROOT / "src"


def validate(value):
    name = value.strip().removeprefix("@")
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,15}", name):
        raise ValueError("请输入 X 用户名，只允许 1 到 15 位字母、数字和下划线。")
    return name.lower()


def configure():
    LOCAL.mkdir(exist_ok=True)
    identity = LOCAL / "owner.txt"
    if identity.exists():
        owner = validate(identity.read_text("utf8"))
    else:
        if (APP / "data" / "index.sqlite").exists():
            raise ValueError("此目录已有数据库，请先恢复原 owner.txt。")
        owner = validate(input("首次配置，请输入你的 X 用户名（无需密码） @"))
        print("本目录将绑定 @" + owner)
        if input("确认后输入 YES，其他输入退出 > ").strip() != "YES":
            raise ValueError("已取消配置")
        with identity.open("x", encoding="utf8") as f:
            f.write(owner)
    db = APP / "data" / "index.sqlite"
    if db.exists():
        import sqlite3
        from contextlib import closing

        with closing(
            sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as c:
            if c.execute("SELECT v FROM settings WHERE k='owner'").fetchone() != (
                owner,
            ):
                raise ValueError("用户名与已有数据库不匹配。新账号请使用独立目录。")
    for line in (ROOT / "sources.txt").read_text("utf8").splitlines():
        rel = Path(line)
        if rel.is_absolute() or rel.drive or ".." in rel.parts:
            raise ValueError("源文件路径无效")
        text = (SOURCE / rel).read_text("utf8")
        text = text.replace("xlocal_owner", owner).replace("XLOCAL_OWNER", owner)
        dst = APP / rel
        if not dst.resolve().is_relative_to(APP.resolve()):
            raise ValueError("运行目录路径无效")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists() or dst.read_text("utf8") != text:
            tmp = dst.with_suffix(dst.suffix + ".tmp")
            tmp.write_text(text, encoding="utf8")
            tmp.replace(dst)
    return owner


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in {
        "start",
        "stop",
        "backup",
        "check",
        "diagnose",
    }:
        raise SystemExit("launcher.py start | stop | backup | check | diagnose")
    command = sys.argv[1]
    if command == "stop" and not APP.exists():
        return 0
    if command != "stop":
        print("本地账号 @" + configure())
    env = {k: v for k, v in os.environ.items() if not k.startswith("X5_")}
    return subprocess.call(
        [sys.executable, "-X", "utf8", "-m", "backend.cli", command], cwd=APP, env=env
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, EOFError) as exc:
        sys.exit(str(exc))
