"""One persistent Chrome context for all interactive tasks."""
from pathlib import Path
import os,sqlite3,time,re
from urllib.parse import urlparse
from contextlib import contextmanager

def base():
    return Path(os.getenv('LOCALAPPDATA') or Path.home())/'XLocalIndex'

def acquire(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    file=path.open('a+b')
    try:
        if os.name=='nt':
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError as e:
        file.close()
        raise RuntimeError('该账号已有程序在运行，或数据目录不可写。请回到原窗口操作。') from e
    return file

def migrate(folder,old):
    dest=folder/'index.sqlite'
    if dest.exists() or not (old/'index.sqlite').is_file():return False
    tmp=folder/'importing.sqlite'
    src=sqlite3.connect((old/'index.sqlite').resolve().as_uri()+'?mode=ro',uri=True,timeout=3)
    target=sqlite3.connect(tmp)
    try:
        src.execute('select i,data from posts limit 1')
        src.backup(target)
        if target.execute('pragma quick_check').fetchone()!=('ok',):raise RuntimeError('旧数据库校验失败')
    finally:
        src.close();target.close()
    tmp.replace(dest)
    return True

def busy_error(e):
    return any(s in str(e).lower() for s in ('opening in existing browser session','profile is already in use','processsingleton','singletonlock','user data directory is already in use'))

class Session:
    def __init__(self):
        self.pw=self.ctx=self.tab=None
        self.path=None
    def closed(self,ctx):
        if self.ctx is ctx:self.ctx=self.tab=None
    def page(self,path,log,stop,*,minimized=False):
        if self.path and path!=self.path:raise RuntimeError('账号改变，请退出后重开')
        self.path=path
        if not self.pw:
            from playwright.sync_api import sync_playwright
            self.pw=sync_playwright().start()
        if self.ctx and self.ctx.browser and not self.ctx.browser.is_connected():
            self.closed(self.ctx)
        if not self.ctx:
            for n in range(2):
                try:
                    window_options = {"args": ["--start-minimized"]} if minimized else {}
                    self.ctx=self.pw.chromium.launch_persistent_context(str(path),channel='chrome',headless=False,no_viewport=True,timeout=30000,handle_sigint=False,**window_options)
                    break
                except Exception as e:
                    if not busy_error(e):raise
                    if n or stop():raise RuntimeError('配置仍占用。请退出旧版程序并关闭它打开的专用 Chrome 窗口，等几秒再选原任务。无需删除配置或重新登录。') from None
                    log('session.busy 等待 4 秒，重试一次')
                    time.sleep(4)
                    if stop():raise KeyboardInterrupt
            self.ctx.on('close',self.closed)
            self.tab=next((p for p in self.ctx.pages if p.url in ('about:blank','chrome://newtab/')),None)
            log('session.open 已打开原账号配置')
        else:log('session.reuse 沿用当前 Chrome')
        if self.tab is None or self.tab.is_closed():self.tab=self.ctx.new_page()
        self.tab.set_default_timeout(12000)
        return self.tab
    def close(self):
        try:
            if self.ctx:self.ctx.close()
        finally:
            if self.pw:self.pw.stop()
            self.__init__()

def same_route(actual,wanted):
    a,b=urlparse(actual),urlparse(wanted)
    if a.scheme!='https' or a.hostname!='x.com':return False
    path=a.path.rstrip('/').lower()
    target=b.path.rstrip('/').lower()
    if path==target:return True
    m=re.fullmatch(r'/(?:\w+|i/web)/status/(\d+)(/likes)?',target)
    if not m:return False
    return bool(re.fullmatch(r'/(?:\w+|i/web)/status/'+m[1]+(m[2] or ''),path))

def temporary(e):
    return any(x in str(e).lower() for x in ('execution context was destroyed','cannot find context with specified id','interrupted by another navigation','net::err_aborted','frame was detached'))

def navigate(page,url,guard,stop,log):
    log('nav.start '+urlparse(url).path)
    try:
        res=page.goto(url,wait_until='domcontentloaded',timeout=45000)
        if res and res.status in (401,403,429):raise RuntimeError('HTTP '+str(res.status)+'，已暂停')
    except Exception as e:
        if not temporary(e) and type(e).__name__!='TimeoutError':raise
        log('nav.wait 跳转中，等待目标页面')
    for _ in range(24):
        if stop():return
        page.wait_for_timeout(500)
        try:
            if page.url=='about:blank':continue
            guard()
            if same_route(page.url,url):
                log('nav.ready '+urlparse(page.url).path)
                return
        except Exception as e:
            if not temporary(e):raise
    raise RuntimeError('未到达目标页面，实际路径 '+urlparse(page.url).path[:90]+'，未记完成')

def read_page(page,url,guard,script,args,log):
    for _ in range(5):
        try:
            guard()
            if same_route(page.url,url):
                result=page.evaluate(script,args)
                if same_route(page.url,url):return result
        except Exception as e:
            if not temporary(e):raise
        log('nav.settle 正在切换网页，等待后重读')
        page.wait_for_timeout(750)
    raise RuntimeError('网页持续跳转，已保留进度')
