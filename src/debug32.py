import re,json,sys,time,traceback,platform,zipfile,uuid
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
from importlib.metadata import version
from session import temporary,navigate

PROBE=r"""() => {
 // X32_ACCOUNT_PROBE
 const all=s=>Array.from(document.querySelectorAll(s));
 const visible=e=>!!e.getClientRects().length;
 const profile=all('[data-testid="AppTabBar_Profile_Link"],[data-testid="AppTabBar_Profile_Link"] a[href],nav a[aria-label],header a[aria-label],[role=navigation] a[title]').filter(e=>
   e.closest('[data-testid="AppTabBar_Profile_Link"]') || /^(profile|个人资料|個人資料|个人主页|我的主页|profil|プロフィール)$/i.test((e.getAttribute('aria-label')||e.title||'').trim()));
 const switchers=all('[data-testid="SideNav_AccountSwitcher_Button"],[data-testid="AccountSwitcher_Button"]');
 const evidence=[];
 for(const a of profile){
   const el=a.closest('a[href]')||a.querySelector('a[href]');
   if(!el||el.origin!==location.origin)continue;
   const m=el.pathname.match(/^\/([a-z0-9_]{1,15})\/?$/i);
   if(m&&!/^(i|home|settings|account|notifications|explore|messages|compose|profile)$/i.test(m[1]))evidence.push(['profile',m[1].toLowerCase()]);
 }
 for(const a of switchers){
   const s=[a.innerText,a.getAttribute('aria-label'),...Array.from(a.querySelectorAll('span'),x=>x.innerText)].join(' ');
   for(const m of s.matchAll(/@([a-z0-9_]{1,15})\b/ig))evidence.push(['switcher',m[1].toLowerCase()]);
 }
 if(all('[data-testid="editProfileButton"]').some(visible)){
   const m=location.pathname.match(/^\/([a-z0-9_]{1,15})\/?$/i);
   if(m)evidence.push(['editProfile',m[1].toLowerCase()]);
 }
 const count=s=>all(s).filter(visible).length;
 return {evidence,ready:document.readyState,hidden:document.hidden,width:innerWidth,height:innerHeight,
  profile:profile.length,switchers:switchers.length,nav:count('nav,[role=navigation]'),main:count('main,[role=main]'),
  articles:count('article'),cells:count('[data-testid=UserCell]'),dialogs:count('[role=dialog]'),loading:count('[role=progressbar]'),
  login:count('[data-testid=loginButton]'),challenge:count('[data-testid=challenge],iframe[src*="captcha"]'),
  compose:count('[data-testid=SideNav_NewTweet_Button],[data-testid=tweetTextarea_0]'),
  home:count('[data-testid=AppTabBar_Home_Link]')};
}"""

def route(url):
    p=urlparse(url)
    if p.hostname!='x.com':return 'other'
    path=p.path.lower().rstrip('/')
    if path in ('/home','/login','/account/access'):return path
    if path.startswith('/i/flow/'):return 'flow'
    if path.endswith('/with_replies'):return 'replies'
    if path.endswith('/likes'):return 'likes'
    return 'status' if '/status/' in path else 'other_x'

class Debug:
    def __init__(self):
        self.path=None
        self.sid=uuid.uuid4().hex[:8]
        self.task='startup'
        self.seq=0
    def setup(self,path):
        self.path=path/'debug32.jsonl'
        try:v=version('playwright')
        except Exception:v='unknown'
        self.event('startup',version='4.0',python=platform.python_version(),system=platform.system(),playwright=v,venv=sys.prefix!=sys.base_prefix)
    def event(self,event,**fields):
        self.seq+=1
        row=dict(time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),seq=self.seq,session=self.sid,task=self.task,event=event,**fields)
        if self.path:
            if self.path.exists() and self.path.stat().st_size>=4000000:self.path.replace(self.path.with_suffix('.previous'))
            with self.path.open('a',encoding='utf8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    def error(self,where,e):
        frames=[f'{Path(f.filename).name}:{f.lineno}:{f.name}' for f in traceback.extract_tb(e.__traceback__)[-8:]]
        reason=next((k for k in ['Timeout','Execution context was destroyed','Target page','HTTP 429','账号不符','无法确认','账号识别','配置仍占用','验证','页面限制','未到达','登录','ERR_'] if k.lower() in str(e).lower()),'unknown')
        self.event('exception',where=where,kind=type(e).__name__,reason=reason,frames=frames,cause=type(e.__cause__).__name__ if e.__cause__ else None)
    def export(self):
        out=self.path.parent/('X_debug_4.0_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.zip')
        with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
            for p in (self.path.with_suffix('.previous'),self.path):
                if p.exists():z.write(p,p.name)
        return out
debug=Debug()

def identify(page,me,guard,stop,log,manual=True):
    snap={}
    started=time.monotonic()
    for stage in range(2):
        if stage:
            if route(page.url)=='/home':break
            log('当前页未显示账号，转到首页重新识别')
            navigate(page,'https://x.com/home',guard,stop,log)
        for turn in range(8 if stage or route(page.url)=='/home' else 4):
            if stop():return False
            try:
                snap=page.evaluate(PROBE)
                evidence=snap.pop('evidence')
                names={x[1] for x in evidence}
                result='missing' if not names else 'match' if names=={me} else 'conflict' if len(names)>1 else 'mismatch'
                sources=sorted({x[0] for x in evidence})
                debug.event('account.probe',stage=stage,attempt=turn+1,route=route(page.url),elapsed_ms=int(1000*(time.monotonic()-started)),sources=sources,result=result,**snap)
                log(f"账号识别 {turn+1} · {route(page.url)} · {result} · 导航 {snap['profile']} 切换器 {snap['switchers']} 主区 {snap['main']} 登录按钮 {snap['login']} 验证 {snap['challenge']}")
                guard()
                if snap['login'] or snap['challenge']:raise RuntimeError('页面要求登录或验证')
                if result=='match':return True
                if names:raise RuntimeError('账号不符或多个账号线索冲突，请检查 Chrome 当前账号')
            except Exception as e:
                debug.error('probe',e)
                if not temporary(e):raise
            page.wait_for_timeout(1000)
    if stop():return False
    if manual and route(page.url)=='/home' and snap.get('main') and (snap.get('switchers') or (snap.get('home') and snap.get('compose'))):
        guard()
        page.bring_to_front()
        print('浏览器有已登录界面，但没有读到账号。请在 Chrome 确认当前账号，再回控制台输入本人 @账号，仅本次任务有效。')
        if input('账号（回车取消） > ').strip().lower().lstrip('@')==me:
            guard()
            debug.event('account.manual',result='confirmed')
            return True
    raise RuntimeError('无法确认当前账号，未写入本次采集。输入 D 诊断或 E 导出日志。')
