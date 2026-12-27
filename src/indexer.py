import re,json,calendar,csv,os,sqlite3
from pathlib import Path
from datetime import datetime,timezone,timedelta
from email.utils import parsedate_to_datetime
from collections import defaultdict,Counter
from html import escape

def uid(x):
    return str(x) if re.fullmatch('[1-9][0-9]{0,21}',str(x)) else ''
def user(x):
    return x.lower() if isinstance(x,str) and re.fullmatch('[a-zA-Z0-9_]{1,15}',x) else ''
def date(i,s=''):
    if s:
        try:return datetime.fromisoformat(s.replace('Z','+00:00')).date().isoformat()
        except ValueError:
            try:return parsedate_to_datetime(s).astimezone(timezone.utc).date().isoformat()
            except Exception:pass
    if len(i) in range(16,21):
        return datetime.fromtimestamp(((int(i)>>22)+1288834974657)/1000,timezone.utc).date().isoformat()
    return ''
def atomic(p,s):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(s,encoding='utf8')
    tmp.replace(p)
def tweets(obj):
    if isinstance(obj,list):
        for v in obj:yield from tweets(v)
    elif isinstance(obj,dict):
        t=obj.get('legacy')
        if isinstance(t,dict) and 'created_at' in t and ('full_text' in t or 'conversation_id_str' in t):
            author=(((obj.get('core') or {}).get('user_results') or {}).get('result') or {})
            u=user((author.get('core') or {}).get('screen_name') or (author.get('legacy') or {}).get('screen_name'))
            if u:yield {**t,'id_str':t.get('id_str') or obj.get('rest_id')},u
        for v in obj.values():
            if isinstance(v,(dict,list)):yield from tweets(v)

class Index:
    def __init__(self,path,me,start,end):
        self.path=path
        self.me,self.start,self.end=me,start,end
        self.db=sqlite3.connect(path/'index.sqlite')
        self.db.execute('create table if not exists posts(i text primary key,data text)')
        self.rows={i:json.loads(s) for i,s in self.db.execute('select * from posts')}
        self.dirty=set()
    def save(self):
        with self.db:
            self.db.executemany('insert or replace into posts values (?,?)',((i,json.dumps(self.rows[i])) for i in self.dirty))
        self.dirty.clear()
    def put(self,i,u='',**data):
        i=uid(i)
        if not i:return
        r=self.rows.setdefault(i,{'date':date(i)})
        u=user(u)
        if u and r.get('u') and u!=r['u']:
            r['conflict']=True
            self.dirty.add(i)
            return
        if u:data['u']=u
        for k,v in data.items():
            if v is None or v=='':continue
            if k=='likes':v=sorted(set(r.get(k,[]))|{user(s) for s in v if user(s) and user(s)!=self.me})
            if k in ['parent','conv'] and r.get(k) and v!=r[k]:r['conflict']=True
            if k=='root' and v and r.get('parent'):continue
            if k=='parent':r['root']=False
            if r.get(k)!=v:r[k]=v;self.dirty.add(i)
        self.dirty.add(i)
        return r
    def add(self,t,u,archive=False):
        i=uid(t.get('id_str') or t.get('id'))
        if not i or not user(u) or any(t.get(k) for k in ('retweeted_status','retweeted_status_id_str','retweeted_status_result')) or re.match('^RT @',t.get('full_text','')):return
        p=uid(t.get('in_reply_to_status_id_str') or t.get('in_reply_to_status_id'))
        a=user(t.get('in_reply_to_screen_name'))
        c=uid(t.get('conversation_id_str') or t.get('conversation_id'))
        if p and int(p)>=int(i) or c and int(c)>int(i):return
        root=not (p or a or t.get('in_reply_to_user_id_str') or t.get('in_reply_to_user_id')) and (c==i or archive and not c)
        n=str(t.get('favorite_count',''))
        r=self.put(i,u,date=date(i,t.get('created_at')),parent=p,target=a,conv=c,root=True if root else None,
                   quote=uid(t.get('quoted_status_id_str')),source='archive' if archive else 'external',
                   count=int(n) if n.isdigit() and (not archive or 'count' not in self.rows.get(i,{})) else None)
        if p:self.put(p,a)
        if c and c!=i:self.put(c,root=True)
        return i
    def archive(self,file):
        s=file.read_text(encoding='utf-8-sig').strip()
        arr=json.loads(re.sub(r'^window\.YTD\.tweets?\.part\d+\s*=\s*','',s).removesuffix(';'))
        if not isinstance(arr,list):raise ValueError('存档格式不匹配')
        ids=set()
        for x in arr:
            t=x.get('tweet',x)
            if 'created_at' not in t:continue
            i=self.add(t,self.me,True)
            if i:ids.add(i)
        self.save()
        return len(ids)
    def backup(self,d):
        if user(d.get('me'))!=self.me or d.get('format')!='x-local-1':raise ValueError('备份账号或版本不一致')
        for i,r in d.get('nodes',{}).items():
            self.put(i,r.get('author'),parent=uid(r.get('parent')),conv=uid(r.get('conversation')),date=date(i,r.get('date')),root=r.get('root') or None,target=user(r.get('target')))
        for k in ('posts','outgoing'):
            for i,r in d.get(k,{}).items():
                p=uid(r.get('parent'))
                self.put(i,self.me,parent=p,target=user(r.get('u')),root=True if k=='posts' else None,date=date(i,r.get('date')),likes=r.get('likes',[]),checked=r.get('checked') or None,count=r.get('count'))
                if p:self.put(p,r.get('u'))
                for j,u in r.get('replies',{}).items():self.put(j,u,parent=i,date=date(j,d.get('replyDates',{}).get(j)))
        self.save()
    def trace(self,i):
        seen=set();roots=set()
        while i:
            if i in seen:return '',''
            seen.add(i)
            r=self.rows.get(i,{})
            if r.get('conflict'):return '',''
            if r.get('conv'):roots.add(r['conv'])
            if r.get('root'):roots.add(i)
            i=r.get('parent')
        if len(roots)!=1:return '',''
        c=roots.pop()
        root=self.rows.get(c,{})
        return c,'' if root.get('conflict') or root.get('parent') else root.get('u','')
    def inrange(self,r):return self.start<=r.get('date','')<=self.end
    def own(self):
        return sorted([i for i,r in self.rows.items() if r.get('u')==self.me and self.inrange(r)],key=int,reverse=True)
    def kind(self,i):
        r=self.rows[i]
        if r.get('conflict'):return '待定'
        if r.get('root') and self.trace(i)[0]==i:return '主帖'
        if not r.get('parent') and not r.get('target') and not (r.get('conv') and r['conv']!=i):return '待定'
        owner=self.trace(i)[1]
        return '自己帖下回评' if owner==self.me else '别人帖下评论' if owner else '评论归属待定'
    def missing(self,include_attempted=False):
        tasks={}
        for i in self.own():
            r=self.rows[i]
            if r.get('conflict') or self.kind(i)=='主帖':continue
            if not r.get('parent'):tasks[i]=1;continue
            k=r['parent'];seen=set()
            while k and k not in seen:
                seen.add(k);v=self.rows.get(k,{})
                if v.get('conflict'):break
                if not v.get('u') or not (v.get('parent') or v.get('root')):
                    tasks[k]=1;break
                k=v.get('parent')
        return [i for i in tasks if include_attempted or not self.rows.get(i,{}).get('attempt')]

    def report(self):
        from repository import setup
        from relations import report
        setup(self)
        return report(self)
