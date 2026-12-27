"""Non-destructive, per-account import and snapshots."""
import json,re,sqlite3
from pathlib import Path
from datetime import datetime
from contextlib import closing
from collections import Counter
from indexer import uid,user

def setup(d):
    d.db.executescript('''
    CREATE TABLE IF NOT EXISTS metadata (k TEXT PRIMARY KEY, v TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS contacts (u TEXT PRIMARY KEY, name TEXT, label TEXT, fan INTEGER, avatar TEXT);
    CREATE TABLE IF NOT EXISTS imports (at TEXT, kind TEXT, before_count INTEGER, after_count INTEGER);
    ''')
    with d.db:
        d.db.execute('insert or ignore into metadata values("owner",?)',(d.me,))
        if d.db.execute("select v from metadata where k='owner'").fetchone()[0]!=d.me:raise ValueError('数据账号不符')
def snapshot(d):
    d.save()
    folder=d.path/'backups';folder.mkdir(exist_ok=True)
    file=folder/datetime.now().strftime('index_%Y%m%d_%H%M%S_%f.sqlite')
    with closing(sqlite3.connect(file)) as dst:
        d.db.backup(dst)
        if dst.execute('pragma quick_check').fetchone()[0]!='ok':raise ValueError('备份验证未通过')
    return file

def read_db(file,me):
    with closing(sqlite3.connect(file.resolve().as_uri()+'?mode=ro',uri=True)) as src:
        src.execute('pragma trusted_schema=off')
        if src.execute('pragma quick_check').fetchone()[0]!='ok':raise ValueError('源数据库损坏')
        tables={x[0] for x in src.execute("select name from sqlite_master where type='table'")}
        if 'posts' not in tables:raise ValueError('缺少帖子表')
        owner=src.execute("select v from metadata where k='owner'").fetchone() if 'metadata' in tables else None
        if owner and owner[0]!=me:raise ValueError('数据库账号不符')
        rows={}
        for i,s in src.execute('select i,data from posts'):
            r=json.loads(s)
            if not uid(i) or not isinstance(r,dict) or any(r.get(k) and not uid(r[k]) for k in ('parent','conv','quote')):raise ValueError('帖子 ID 无效')
            if r.get('u') and not user(r['u']):raise ValueError('无效作者')
            if not isinstance(r.get('likes',[]),list):raise ValueError('点赞记录格式异常')
            if r.get('likes'):r['likes']=sorted({user(x) for x in r['likes'] if user(x) and user(x)!=me})
            rows[i]=r
        authors=Counter(r['u'] for r in rows.values() if r.get('source')=='archive' and r.get('u'))
        if not owner and authors and authors.most_common(1)[0][0]!=me:raise ValueError('存档作者与当前账号不一致')
        contacts=list(src.execute('select u,name,label,fan,avatar from contacts')) if 'contacts' in tables else []
        return rows,contacts

def contact(d,u,name='',label='',fan=None,avatar=''):
    u=user(u)
    if not u:return
    if not isinstance(avatar,str) or not re.fullmatch(r'data:image/(?:jpeg|png|webp|gif);base64,[A-Za-z0-9+/=]+',avatar):avatar=''
    d.db.execute("""insert into contacts values(?,?,?,?,?) on conflict(u) do update set
    name=coalesce(nullif(excluded.name,''),contacts.name),label=coalesce(nullif(excluded.label,''),contacts.label),
    fan=coalesce(excluded.fan,contacts.fan),avatar=coalesce(nullif(excluded.avatar,''),contacts.avatar)""",
    (u,str(name or '')[:120],str(label or '')[:48],fan,avatar))
def extension(d,data):
    if user(data.get('me'))!=d.me:raise ValueError('备份账号不一致')
    fmt=data.get('format')
    if fmt=='x-local-1':
        d.backup(data)
        for i,v in data.get('nodes',{}).items():
            if v.get('quote'):d.put(i,quote=uid(v.get('quote')))
    if fmt in ('x-local-1','x-fans-14'):
        fans=set(data.get('fans',[]))
        groups=data.get('groups',{});people=data.get('people',{})
        if 'fans' in data:d.db.execute('update contacts set fan=0 where fan=1')
        for u in fans|set(groups)|set(people):
            contact(d,u,people.get(u,{}).get('name'),groups.get(u),int(u in fans) if 'fans' in data else None)
    bundle=data if fmt=='x-avatars-17' else data.get('avatars') or {}
    if bundle.get('me')==d.me:
        for pic in bundle.get('entries',[]):contact(d,pic.get('u'),avatar=f"data:{pic.get('type')};base64,{pic.get('data')}")
def ingest(d,file):
    file=Path(file);before=len(d.rows)
    if file.resolve()==(d.path/'index.sqlite').resolve():raise ValueError('不能将当前数据库导入自身')
    suffix=file.suffix.lower()
    if suffix in ('.sqlite','.db'):
        records,people=read_db(file,d.me)
        for i,r in records.items():
            if i not in d.rows:
                d.rows[i]=r;d.dirty.add(i);continue
            local=d.rows[i]
            fields={k:v for k,v in r.items() if k!='u' and (not local.get(k) or k in ('likes','parent','conv'))}
            if 'count' in local and local['count']>=0:fields.pop('count',None)
            if local.get('root') and r.get('parent') or local.get('parent') and r.get('root'):fields['conflict']=True
            d.put(i,r.get('u'),**fields)
        for row in people:contact(d,*row)
    elif suffix=='.json':
        data=json.loads(file.read_text(encoding='utf-8-sig'))
        if not isinstance(data,dict) or data.get('format') not in ('x-local-1','x-fans-14','x-avatars-17'):return None
        extension(d,data)
    elif re.fullmatch(r'tweets?(?:[-_]part\d+)?\.js',file.name,re.I):d.archive(file)
    else:return None
    d.save()
    n=d.db.execute('select count(*) from posts').fetchone()[0]
    if n!=len(d.rows):raise RuntimeError('数据库记录数不一致')
    with d.db:d.db.execute('insert into imports values(?,?,?,?)',(datetime.now().isoformat(),suffix,before,n))
    return f'{file.name} · 新增 {n-before:,} 个 ID · 回读 {n:,} 个 ID'

def safe_import(d,file):
    # Stage changes in a temporary SQLite replica; only transfer verified data.
    from tempfile import TemporaryDirectory
    from indexer import Index
    d.save()
    with TemporaryDirectory(dir=d.path) as tmp:
        with closing(sqlite3.connect(Path(tmp)/'index.sqlite')) as copy:d.db.backup(copy)
        stage=Index(Path(tmp),d.me,d.start,d.end)
        try:
            result=ingest(stage,file)
            if result is None:return
            if stage.db.execute('pragma quick_check').fetchone()[0]!='ok':raise ValueError('导入校验失败')
            stage.db.backup(d.db)
            d.rows=stage.rows
            return result
        finally:stage.db.close()
