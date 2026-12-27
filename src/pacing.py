"""Conservative reply scroll pacing and a persistent account cooldown."""
import random,time,json,math
from email.utils import parsedate_to_datetime
from datetime import datetime
from indexer import atomic

def pace(snap,stuck,rng=random):
    viewport=max(1,int(snap.get('viewport') or 800))
    delta=min(max(0,int(snap.get('step',0))),round(viewport*rng.uniform(.65,1.10)))
    if snap.get('busy') or not snap.get('cards'):return 0,rng.randint(1500,2500)
    if stuck>=2 and stuck%4:return 0,rng.randint(1800,3000)
    return delta,rng.randint(1200,2200)

def deadline(headers,now):
    raw=str(headers.get('retry-after','')).strip()
    values=[]
    try:
        until=now+int(raw) if raw.isdigit() else parsedate_to_datetime(raw).timestamp()
        if now<until<253402300000:values.append(until)
    except (ValueError,TypeError,OverflowError,OSError):pass
    try:
        reset=int(headers.get('x-rate-limit-reset',''))
        if now<reset<253402300000:values.append(reset)
    except (ValueError,TypeError,OverflowError):pass
    return math.ceil(max(values)+5) if values else math.ceil(now+900)

class Cooldown:
    def __init__(self,path,clock=time.time,scope=''):
        self.path=path/('cooldown-'+scope+'.json' if scope else 'cooldown.json')
        self.clock=clock
        self.until=json.loads(self.path.read_text())['until'] if self.path.exists() else 0
        legacy=path/'cooldown.json'
        if scope and legacy.exists():self.until=max(self.until,json.loads(legacy.read_text())['until'])
    def note(self,headers):
        self.until=max(self.until,deadline(headers,self.clock()))
        atomic(self.path,json.dumps(dict(until=self.until)))
        return self.message()
    def message(self):
        return 'HTTP 429 限流，已保存进度。请在本机时间 '+datetime.fromtimestamp(self.until).strftime('%Y-%m-%d %H:%M:%S')+' 之后手动重试'
    def check(self):
        if self.clock()<self.until:raise RuntimeError('LOCAL_COOLDOWN · 之前的 429 仍在冷却，未请求服务器')
