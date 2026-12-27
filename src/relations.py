"""Derive directed interactions and evidence from a local index."""
from collections import defaultdict,Counter
from datetime import date
from pathlib import Path
import json,csv,io
from indexer import atomic,user,uid

def streak(days):
    best=run=0;last=None
    for s in sorted(days):
        n=date.fromisoformat(s).toordinal()
        run=run+1 if last==n-1 else 1
        best=max(run,best);last=n
    return best

def build(d):
    contacts={u:dict(name=name,group=g,fan=f,pic=pic) for u,name,g,f,pic in d.db.execute('select * from contacts') if user(u)}
    direct=Counter();people=defaultdict(list);counts=Counter();pairs=defaultdict(list);entries=[]
    types={'主帖':'主帖赞','自己帖下回评':'回评赞','别人帖下评论':'外评赞','评论归属待定':'归属待定赞','待定':'未分类赞'}
    def emit(u,what,i,r,p,c,a):
        if not user(u) or u==d.me:return
        row=[r['date'],what,i,p,c,a]
        people[u].append(row);entries.append([u,what,i,p,c,a,r['date']]);counts[what]+=1
    for i,r in d.rows.items():
        u=r.get('u')
        if not d.inrange(r) or not u:continue
        if r.get('conflict'):counts['冲突']+=1;continue
        p=r.get('parent','');par=d.rows.get(p,{})
        a=par.get('u') or r.get('target','')
        if par.get('conflict') or (r.get('target') and a!=r['target']):a=''
        c,_=d.trace(i)
        if u!=d.me:
            if a==d.me and p and par.get('u')==d.me:
                kind=d.kind(p)
                emit(u,'回复我主帖' if kind=='主帖' else '回复我评论' if kind!='待定' else '回复我未分类帖',i,r,p,c,a)
            continue
        kind=d.kind(i);counts['本人']+=1;counts[kind]+=1
        bucket='主帖' if kind=='主帖' else '评论' if kind!='待定' else '待定'
        counts[bucket+'合计']+=1
        if r.get('checked'):counts[bucket+'已查']+=1
        elif r.get('count')==0:counts[bucket+'零赞']+=1
        else:counts[bucket+'待查']+=1
        if p and a and a!=d.me:
            if c==p and d.trace(i)[1]==a:direct[a]+=1
            emit(a,'我回复',i,r,p,c,a)
        for b in set(r.get('likes',[])):
            emit(b,types[kind],i,r,p,c,a)
            if p and a and a!=d.me and b not in (a,d.me) and kind in ('别人帖下评论','评论归属待定'):
                pairs[b,a,kind].append((i,r['date'],c))
    users=[]
    for u in set(contacts)|set(people):
        ev=sorted(people[u],reverse=True)
        if not ev and not contacts.get(u,{}).get('fan'):continue
        stat=Counter(e[1] for e in ev)
        days={e[0] for e in ev if not e[1].endswith('赞')}
        sent=stat['我回复'];incoming=sum(v for k,v in stat.items() if k.startswith('回复我'))
        liked=sum(v for k,v in stat.items() if k.endswith('赞'))
        label=('有双向回复' if sent and incoming else '仅见我回复' if sent else '仅见对方回复' if incoming else '仅见点赞' if liked else '未见记录')
        users.append(dict(u=u,**contacts.get(u,{}),sent=sent,direct=direct[u],received=incoming,main=stat['主帖赞'],comments=stat['回评赞']+stat['外评赞']+stat['归属待定赞'],other=stat['未分类赞'],days=len(days),streak=streak(days),last=max(days,default=''),events=ev,label=label,total=len(ev),onMain=stat['回复我主帖'],onReply=stat['回复我评论'],follow=stat['回评赞'],outside=stat['外评赞'],unknown=stat['归属待定赞']))
    users.sort(key=lambda x:(-x['total'],x['u']))
    main={x['u'] for x in users if x['main']}
    hits=[]
    for (b,a,k),events in pairs.items():
        if b in main or len(events)<2:continue
        days={v[1] for v in events}
        hits.append(dict(b=b,a=a,kind=k,n=len(events),days=len(days),streak=streak(days),ids=[v[0] for v in events],roots=len({v[2] for v in events if v[2]})))
    hits.sort(key=lambda x:-x['n'])
    return dict(me=d.me,start=d.start,end=d.end,users=users,counts=dict(counts),pairs=hits,ids=len(d.rows)),entries

def report(d):
    d.save()
    info,entries=build(d)
    data=json.dumps(info,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    template=Path(__file__).with_name('dashboard.html').read_text(encoding='utf8')
    atomic(d.path/'report.html',template.replace('/*DATA*/',data))
    def export(name,head,rows):
        buf=io.StringIO(newline='')
        w=csv.writer(buf);w.writerow(head.split())
        for row in rows:w.writerow(["'"+s if isinstance(s,str) and (len(s)>=15 and s.isdigit() or s.startswith(('=','+','-','@'))) else s for s in row])
        atomic(d.path/(name+'.csv'),'\ufeff'+buf.getvalue())
    export('events','账号 互动 帖子ID 上级ID 主帖ID 回复对象 日期',entries)
    export('rank','账号 我回复 回复我 主帖赞 评论赞 未分类赞 回复天数 连续天数 最近回复 方向 主帖收到回复 评论收到回复 回评赞 外评赞 归属待定赞',([u[k] for k in 'u sent received main comments other days streak last label onMain onReply follow outside unknown'.split()] for u in info['users']))
    export('pairs','点赞者 我回复的对象 评论数 评论ID 归属 涉及日期数',([x['b'],x['a'],x['n'],' '.join(x['ids']),x['kind'],x['days']] for x in info['pairs'] if x['kind']=='别人帖下评论'))
    c=info['counts']
    return f"{d.start} 至 {d.end} UTC · 索引 {len(d.rows):,} · 本人 {c.get('本人',0):,} · 我回复 {c.get('我回复',0):,} · 主帖赞 {c.get('主帖赞',0)} · 关系表 {len(info['users'])} 人"

def export_posts(d):
    temp=d.path/'posts.csv.tmp'
    with temp.open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f)
        out.writerow('ID 作者 日期 上级ID 上级作者 主帖ID 主帖作者 类型 已知获赞 显示赞数 已查 引用ID 冲突'.split())
        for i,r in d.rows.items():
            c,o=d.trace(i);p=r.get('parent','');u=r.get('u','')
            row=[i,u,r.get('date',''),p,d.rows.get(p,{}).get('u') or r.get('target',''),c,o,d.kind(i) if u==d.me else '上下文',len(r.get('likes',[])),r.get('count',''),bool(r.get('checked')),r.get('quote',''),bool(r.get('conflict'))]
            out.writerow(["'"+s if isinstance(s,str) and (len(s)>=15 and s.isdigit() or s.startswith(('=','+','-','@'))) else s for s in row])
    temp.replace(d.path/'posts.csv')
