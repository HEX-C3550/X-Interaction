import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from indexer import Index, uid, user
from repository import ingest, read_db, setup

ME = "xlocal_owner"
ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("X5_DATA", ROOT / "data"))
OLD = ROOT / "session"
GROUPS = (
    "未分类 日常推友 核心推友 科技大V 小号关注者 可疑账号 移除候选 已移除粉丝".split()
)


def now():
    return datetime.now(timezone.utc).isoformat()


def stamp(v):
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v)
    except ValueError:
        d = parsedate_to_datetime(v)
    return d.astimezone(timezone.utc).isoformat() if d.tzinfo else v


def check(c):
    if (
        c.execute("pragma integrity_check").fetchone()[0] != "ok"
        or c.execute("pragma foreign_key_check").fetchone()
    ):
        raise ValueError("完整性验证失败")


def backup(c, folder, tag="v5"):
    folder = Path(folder) / "backups"
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / (
        tag + "-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".sqlite"
    )
    with closing(sqlite3.connect(path)) as dst:
        c.backup(dst)
        check(dst)
    return path


def readonly(p):
    c = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)
    c.execute("pragma trusted_schema=off")
    return c


def connect(folder=DATA):
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / "index.sqlite"
    c = sqlite3.connect(path, timeout=60, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("pragma foreign_keys=on")
    c.execute("pragma trusted_schema=off")
    version = c.execute("pragma user_version").fetchone()[0]
    if version != 5:
        if c.execute("select 1 from sqlite_master").fetchone():
            backup(c, folder)
            c.close()
            raise ValueError("请将旧库通过导入功能迁移")
        c.executescript(Path(__file__).with_name("schema.sql").read_text("utf8"))
    if setting(c, "owner") != ME:
        raise ValueError("账号不匹配")
    c.execute("pragma journal_mode=wal")
    ensure_collection(c, folder)
    return c


def ensure_collection(c, folder):
    if c.execute("select 1 from schema_migrations where version=501").fetchone():
        return
    backup(c, folder)
    with c:
        c.execute("begin immediate")
        c.execute("create index if not exists targets on tweets(target)")
        c.execute("create index if not exists alias_keys on user_aliases(k)")
        c.execute(
            "create table if not exists collection_progress(mode text,i text,at text,state text,seen integer,expected integer,primary key(mode,i))"
        )
        c.execute("insert or ignore into schema_migrations(version) values(501)")


def setting(c, k):
    return c.execute("select v from settings where k=?", (k,)).fetchone()[0]


def restore(c, folder, name):
    if not re.fullmatch(r"v5-[\d-]+\.sqlite", name):
        raise ValueError("备份名称错误")
    with closing(readonly(folder / "backups" / name)) as src:
        check(src)
        if (
            setting(src, "owner") != ME
            or src.execute("pragma user_version").fetchone()[0] != 5
        ):
            raise ValueError("版本或账号不符")
        backup(c, folder)
        src.backup(c)
        check(c)
    ensure_collection(c, folder)


def person(c, h=None, num=None, name=None, avatar=None, pic=None):
    h = user(h)
    if isinstance(name, str):
        name = name.strip()[:120]
        if not name or name.lower() == "@" + h:
            name = None
    num = uid(num)
    if not (h or num):
        return None
    old = (
        c.execute("select k from user_aliases where handle=?", (h,)).fetchone()
        if h
        else None
    )
    k = old[0] if old else "@" + h
    if num:
        if old and k != num:
            if not k.startswith("@"):
                raise ValueError("账号数字 ID 冲突")
            if not c.execute("select 1 from users where k=?", (num,)).fetchone():
                c.execute("update users set k=?,id=? where k=?", (num, num, k))
            else:
                for t, col in [
                    ("tweets", "u"),
                    ("tweets", "target"),
                    ("user_aliases", "k"),
                    ("follow_history", "k"),
                    ("likes", "b"),
                    ("follows", "k"),
                    ("user_avatars", "k"),
                ]:
                    c.execute(
                        f"update or ignore {t} set {col}=? where {col}=?", (num, k)
                    )
                    c.execute(f"delete from {t} where {col}=?", (k,))
                # Preserve both local notes when a handle is resolved to an existing ID.
                prior = c.execute(
                    "select label,note,name from users where k=?", (k,)
                ).fetchone()
                c.execute(
                    """update users set
                    label=case when label='未分类' then ? else label end,
                    note=case when coalesce(note,'')='' then ?
                              when coalesce(?,'')='' or note=? then note
                              else note||char(10)||? end,
                    name=coalesce(name,?) where k=?""",
                    (prior[0], prior[1], prior[1], prior[1], prior[1], prior[2], num),
                )
                c.execute("delete from users where k=?", (k,))
        k = num
    if not old or num:
        c.execute(
            "insert or ignore into users(k,id,handle) values(?,?,?)",
            (k, num or None, h or None),
        )
    if h and not old:
        c.execute("insert into user_aliases values(?,?)", (h, k))
    if avatar and not re.fullmatch(
        r"https://pbs\.twimg\.com/profile_images/[\w./-]+", avatar
    ):
        avatar = None
    if num or name or avatar:
        c.execute(
            "update users set handle=coalesce(?,handle),name=coalesce(?,name),avatar=coalesce(?,avatar) where k=?",
            (h or None, name or None, avatar or None, k),
        )
    if pic and re.fullmatch(
        r"data:image/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+", pic
    ):
        c.execute("insert or replace into user_avatars values(?,?)", (k, pic))
    return k


def follow(c, kind, k, active, src):
    if kind not in ("followers", "following") or not k:
        raise ValueError("名单无效")
    row = c.execute(
        "select active from follows where kind=? and k=?", (kind, k)
    ).fetchone()
    if not row or row[0] != active:
        vals = (kind, k, active, src, now())
        c.execute("insert or replace into follows values(?,?,?,?,?)", vals)
        c.execute("insert into follow_history values(?,?,?,?,?)", vals)


def snapshot(c, kind, keys, complete, src):
    keys = set(keys)
    if None in keys:
        raise ValueError("名单含未知身份")
    if complete:
        identity_types = {x.startswith("@") for x in keys}
        for (k,) in list(
            c.execute("select k from follows where kind=? and active=1", (kind,))
        ):
            # A numeric-only export cannot disprove membership of an unresolved handle.
            if k not in keys and (not keys or k.startswith("@") in identity_types):
                follow(c, kind, k, 0, src)
    for k in keys:
        follow(c, kind, k, 1, src)


def post(c, r, src):
    i = uid(r["tweet_id"])
    if not i:
        raise ValueError("无效帖子 ID")
    h = r.get("author_handle")
    u = person(
        c,
        h,
        r.get("author_id"),
        r.get("display_name"),
        r.get("avatar_url"),
        r.get("image"),
    )
    a = person(c, r.get("reply_target"), r.get("target_id"))
    p, conv, q = [
        uid(r.get(f)) or None
        for f in ("parent_tweet_id", "conversation_id", "quoted_tweet_id")
    ]
    root = bool(r.get("root") or conv == i)
    old = c.execute("select * from tweets where i=?", (i,)).fetchone()
    conflict = bool(r.get("conflict"))
    for field, v in dict(u=u, parent=p, target=a, conv=conv, quote=q).items():
        if old and v and old[field] and v != old[field]:
            conflict = True
            c.execute(
                "insert or ignore into conflicts values(?,?,?,?,?)",
                (i, field, old[field], v, src),
            )
    if (root or old and old["root"]) and (
        p
        or a
        or conv
        and conv != i
        or old
        and (old["parent"] or old["target"] or old["conv"] and old["conv"] != i)
    ):
        conflict = True
    if conflict:
        c.execute(
            "insert or ignore into conflicts values(?,?,?,?,?)",
            (i, "relationship", "inconsistent", "review", src),
        )
    try:
        dt = stamp(r.get("created_at"))
    except (ValueError, TypeError, OverflowError):
        dt = None
    missing = dict(r.get("missing") or {})
    if old and old["missing"] and "POST_ID" in old["missing"]:
        if not dt or len(dt) <= 10:
            missing["created_at"] = "POST_ID"
        else:
            c.execute("update tweets set created=? where i=?", (dt, i))
    if not dt and src in (
        "extension",
        "notification",
        "automatic",
        "playwright",
        "my-like",
    ):
        from .fresh import published

        if not old or not old["created"]:
            dt = published(i)
            if dt:
                missing["created_at"] = "POST_ID"

    values = [
        i,
        u,
        dt,
        p,
        a,
        conv,
        q,
        root,
        conflict,
        *[
            int(v) if str(v).isdigit() and len(str(v)) <= 15 else None
            for v in (r.get(f + "_count") for f in ("like", "reply", "repost"))
        ],
        src,
        r.get("observed_at") or now(),
        json.dumps(missing),
        r.get("post_type"),
    ]
    c.execute(
        """insert into tweets values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) on conflict(i) do update set
 u=coalesce(u,excluded.u),created=case when length(excluded.created)>length(coalesce(created,'')) then excluded.created else created end,
 parent=coalesce(parent,excluded.parent),target=coalesce(target,excluded.target),conv=coalesce(conv,excluded.conv),quote=coalesce(quote,excluded.quote),
 root=max(coalesce(root,0),excluded.root),conflict=max(conflict,excluded.conflict),likes=case when excluded.source like 'tweets%.js' and likes is not null then likes else coalesce(excluded.likes,likes) end,replies=coalesce(excluded.replies,replies),reposts=coalesce(excluded.reposts,reposts),observed=excluded.observed,missing=excluded.missing,kind=coalesce(excluded.kind,kind)""",
        values,
    )
    record = {k: v for k, v in r.items() if k not in ("image", "observed_at")}
    c.execute(
        "insert or ignore into evidence values(?,?,?)",
        (i, src, json.dumps(record, sort_keys=True)),
    )
    for b in r.get("likers", []):
        like(c, i, person(c, b), src)
    return bool(old)


def like(c, i, b, src, at=None):
    if not uid(i) or not b:
        raise ValueError("点赞记录无效")
    c.execute(
        "insert or ignore into tweets(i,source,observed) values(?,?,?)", (i, src, now())
    )
    c.execute(
        "insert into likes values(?,?,?,?,?) on conflict(i,b) do update set at=coalesce(at,excluded.at)",
        (i, b, stamp(at), src, now()),
    )


def legacy(c, rows, people, src):
    for i, r in rows.items():
        post(
            c,
            dict(
                tweet_id=i,
                author_handle=r.get("u"),
                parent_tweet_id=r.get("parent"),
                conversation_id=r.get("conv"),
                quoted_tweet_id=r.get("quote"),
                reply_target=r.get("target"),
                root=r.get("root"),
                created_at=r.get("date"),
                like_count=r.get("count"),
                likers=r.get("likes", []),
                conflict=r.get("conflict"),
                legacy=r,
            ),
            src,
        )
    for h, n, g, f, pic in people:
        k = person(c, h, name=n, pic=pic)
        if g:
            c.execute("update users set label=? where k=? and label='未分类'", (g, k))
        if f:
            follow(c, "followers", k, 1, src)


def enrich_mentions(c, arr):
    # Match only known identities. Historical mentions must not overwrite live profiles.
    latest = {}
    owners = {}
    for row in arr:
        t = row.get("tweet", row)
        order = int(uid(t.get("id_str") or t.get("id")) or 0)
        for item in (t.get("entities") or {}).get("user_mentions") or []:
            num = uid(item.get("id_str") or item.get("id"))
            handle = user(item.get("screen_name"))
            name = (item.get("name") or "").strip()[:120]
            if not num or not handle or not name:
                continue
            owners.setdefault(handle, set()).add(num)
            if num not in latest or order > latest[num][0]:
                latest[num] = (order, handle, name)
    changed = 0
    for num, (_, h, name) in latest.items():
        existing = c.execute(
            "select handle,name from users where k=?", (num,)
        ).fetchone()
        alias = c.execute("select k from user_aliases where handle=?", (h,)).fetchone()
        if not existing and not alias:
            continue
        if existing and existing[1] and existing[1].lower() != "@" + h:
            continue
        if len(owners[h]) > 1 or alias and alias[0] not in ("@" + h, num):
            if not existing:
                continue
            h = None
        if existing and existing[0]:
            h = existing[0]
        person(c, h, num, name)
        changed += 1
    return changed


def groups(c):
    row = c.execute("select v from settings where k='custom_groups'").fetchone()
    extra = json.loads(row[0]) if row else []
    return list(
        dict.fromkeys(
            GROUPS
            + extra
            + [
                r[0]
                for r in c.execute("select distinct label from users where label<>''")
            ]
        )
    )


def archive(c, path, complete):
    src = path.name.lower()
    key = src.split(".")[0].split("-")[0].split("_")[0]
    arr = json.loads(
        re.sub(
            r"^window\.YTD\.\w+\.part\d+\s*=\s*",
            "",
            path.read_text("utf-8-sig").strip(),
        ).removesuffix(";")
    )
    if not isinstance(arr, list):
        raise ValueError("格式错误")
    if key == "like":
        me = person(c, ME)
        seen = now()
        pairs = [
            (uid(t["tweetId"]), me, stamp(t.get("likedAt")), src, seen)
            for item in arr
            for t in (item.get("like", item),)
        ]
        if any(not row[0] for row in pairs):
            raise ValueError("存档点赞 ID 无效")
        c.executemany(
            "insert or ignore into tweets(i,source,observed) values(?,?,?)",
            ((r[0], src, seen) for r in pairs),
        )
        c.executemany(
            "insert into likes values(?,?,?,?,?) on conflict(i,b) do update set at=coalesce(at,excluded.at)",
            pairs,
        )
        return len(pairs)
    keys = []
    for x in arr:
        t = x.get(key.rstrip("s"), x)
        if key == "account":
            if user(t.get("username")) != ME:
                raise ValueError("存档账号不符")
            person(c, ME, t.get("accountId"), t.get("accountDisplayName"))
        elif key == "profile":
            person(c, ME, avatar=t.get("avatarMediaUrl"))
        elif key in ("follower", "following"):
            keys.append(person(c, t.get("screenName"), t.get("accountId")))
        else:
            p = t.get("in_reply_to_status_id_str") or t.get("in_reply_to_status_id")
            a = t.get("in_reply_to_screen_name")
            num = t.get("in_reply_to_user_id_str") or t.get("in_reply_to_user_id")
            conv = t.get("conversation_id_str") or t.get("conversation_id")
            rt = bool(
                t.get("retweeted_status_id_str")
                or t.get("full_text", "").startswith("RT @")
            )
            post(
                c,
                dict(
                    tweet_id=t.get("id_str") or t["id"],
                    author_handle=ME,
                    parent_tweet_id=p,
                    reply_target=a,
                    target_id=num,
                    conversation_id=conv,
                    quoted_tweet_id=t.get("quoted_status_id_str")
                    or t.get("quoted_status_id"),
                    root=not (rt or p or num or a or conv),
                    post_type="repost" if rt else None,
                    created_at=t.get("created_at"),
                    like_count=t.get("favorite_count"),
                    repost_count=t.get("retweet_count"),
                ),
                src,
            )
    if key in ("follower", "following"):
        snapshot(c, "followers" if key == "follower" else key, keys, complete, src)
    elif key in ("tweet", "tweets"):
        enrich_mentions(c, arr)
    return len(arr)


def counts(c):
    result = {
        t: c.execute("select count(*) from " + t).fetchone()[0]
        for t in ["tweets", "likes", "users", "replies", "conflicts"]
    }
    result["flagged_tweets"] = c.execute(
        "select count(*) from tweets where conflict=1"
    ).fetchone()[0]
    return result


def load(c, path, folder=DATA, complete=False, *, archive_only=False):
    path = Path(path).resolve()
    if path.is_dir():
        if (path / "data" / "account.js").exists():
            path = path / "data"
        files = [
            p
            for p in path.iterdir()
            if allowed(p) and (not archive_only or p.resolve().suffix.lower() == ".js")
        ]
        if any(p.suffix.lower() == ".js" for p in files):
            files = [p for p in files if p.suffix.lower() == ".js"]
        if not files:
            raise ValueError(
                "未找到 X 存档文件，请选择解压后的 data 目录"
                if archive_only
                else "没有找到支持的文件"
            )
        return [
            load(c, p, folder, complete, archive_only=archive_only)
            for p in sorted(
                files, key=lambda x: (x.name.lower() != "account.js", x.name)
            )
        ]
    if archive_only and (path.suffix.lower() != ".js" or not allowed(path)):
        raise ValueError("请选择解压后的 X 存档目录或支持的存档 JS 文件")
    if not allowed(path) or path == (folder / "index.sqlite").resolve():
        raise ValueError("文件类型错误或导入自身")
    src = path.name
    report = dict(source=src, before=counts(c))
    rows = None
    if path.suffix.lower() in (".sqlite", ".db"):
        with closing(readonly(path)) as db:
            check(db)
            path = backup(db, folder, "legacy")
        report["backup"] = path.name
        rows, people = read_db(path, ME)
        if not any(r.get("u") == ME for r in rows.values()) and rows:
            with closing(readonly(path)) as db:
                if not db.execute(
                    "select 1 from metadata where k='owner' and v=?", (ME,)
                ).fetchone():
                    raise ValueError("归属未知")
        report.update(
            ids=len(rows),
            likes=sum(len(r.get("likes", [])) for r in rows.values()),
            contacts=len(people),
        )
    digest = hashlib.sha256(
        (src.lower() + str(complete)).encode() + path.read_bytes()
    ).hexdigest()
    if c.execute("select 1 from import_history where hash=?", (digest,)).fetchone():
        return dict(source=src, duplicate=True)
    backup(c, folder)
    with c:
        if rows is not None:
            legacy(c, rows, people, src)
            missing = rows.keys() - {i for (i,) in c.execute("select i from tweets")}
            if missing:
                raise ValueError("迁移 ID 缺失")
            for i, r in rows.items():
                for b in r.get("likes", []):
                    if not c.execute(
                        "select 1 from likes where i=? and b=?", (i, person(c, b))
                    ).fetchone():
                        raise ValueError("点赞缺失")
        elif path.suffix.lower() == ".json":
            with TemporaryDirectory(dir=folder) as tmp:
                d = Index(Path(tmp), ME, "", "")
                with closing(d.db):
                    setup(d)
                    if not ingest(d, path):
                        raise ValueError("不支持的备份")
                    legacy(c, d.rows, list(d.db.execute("select * from contacts")), src)
                    if complete and "fans" in json.loads(path.read_text("utf-8-sig")):
                        snapshot(
                            c,
                            "followers",
                            [
                                person(c, h)
                                for (h,) in d.db.execute(
                                    "select u from contacts where fan=1"
                                )
                            ],
                            True,
                            src,
                        )
        else:
            report["records"] = archive(c, path, complete)
        check(c)
        report.update(after=counts(c), integrity="ok")
        c.execute(
            "insert into import_history values(?,?,?,?)",
            (digest, src, json.dumps(report), now()),
        )
    out = folder / "reports"
    out.mkdir(exist_ok=True)
    (out / (digest + ".json")).write_text(
        json.dumps(report, indent=2, ensure_ascii=False), "utf8"
    )
    return report


def allowed(p):
    return p.is_file() and (
        p.suffix.lower() in (".sqlite", ".db", ".json")
        or re.fullmatch(
            r"(tweets?(?:[-_]part\d+)?|account|profile|like|follower|following)\.js",
            p.name,
            re.I,
        )
    )
