"""Verify ownership before a public dashboard import, including single files."""

from indexer import uid, user

from . import store
from .like_tools import archive_rows


def verify_archive(c, path):
    folder = path.parent if path.is_file() else path
    if path.is_dir() and (path / "data" / "account.js").is_file():
        folder = path / "data"
    account = folder / "account.js"
    if not account.is_file() or account.is_symlink() or path.is_symlink():
        raise ValueError("需要同一存档中的 account.js，请选择完整解压目录")
    if path.is_dir() and any(
        p.is_symlink() for p in folder.iterdir() if store.allowed(p)
    ):
        raise ValueError("请使用原始存档文件")
    rows = archive_rows(account)
    if len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError("账号文件格式不符")
    info = rows[0].get("account")
    if not isinstance(info, dict) or user(info.get("username")) != store.ME:
        raise ValueError("存档账号与本机配置不同")
    number = uid(info.get("accountId"))
    known = c.execute(
        "select k from user_aliases where handle=?", (store.ME,)
    ).fetchone()
    if not number or (known and known[0].isdigit() and known[0] != number):
        raise ValueError("存档账号数字 ID 缺失或不一致")
