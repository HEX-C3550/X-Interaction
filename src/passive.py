"""Read the current tab on demand. No navigation, clicks or scrolling."""
import re
from urllib.parse import urlparse
from debug32 import PROBE,debug
from indexer import uid,user,date
from session import temporary

def operation(path):
    name=path.rstrip('/').split('/')[-1]
    if name in ('UserTweetsAndReplies','UserTweets','TweetDetail','TweetResultByRestId','TweetResultsByRestIds','Favoriters','NotificationsAll','HomeTimeline','WhoToFollow','UserByScreenName'):return name
    return 'other'

def watch(page,d,conv,like,drain,stop,log):
    page.bring_to_front()
    log('手动阅读模式 · 在当前专用标签中浏览本人回复页、帖子详情或本人点赞页。回控制台按 Ctrl+C 保存退出。')
    last=None
    while not stop():
        page.wait_for_timeout(450)
        if stop():break
        url=page.url
        link=urlparse(url)
        path=link.path.lower().rstrip('/')
        match=re.fullmatch(r'/(\w+|i/web)/status/(\d+)(/likes)?',path)
        if link.hostname!='x.com' or not match and path!='/'+d.me+'/with_replies':continue
        try:
            check=page.evaluate(PROBE)
            if check['login'] or check['challenge']:raise RuntimeError('需要登录或验证')
            who={u for _,u in check['evidence']}
            if who and who!={d.me}:raise RuntimeError('账号不符，手动记录已暂停')
            if not who:
                if last!='unknown':log('暂时无法确认账号，等待导航栏出现');last='unknown'
                continue
            n=drain()
            if page.url!=url:continue
            i=match[2] if match else ''
            if match and match[3]:
                if d.rows.get(i,{}).get('u')!=d.me:continue
                result=page.evaluate(like,[d.me,i])
                if page.url!=url or result.get('error'):continue
                group=result.get('users',[])
                if group:d.put(i,likes=group)
                sig=(path,tuple(group));k=len(group)
            else:
                result=page.evaluate(conv,[d.me,i,False,match[1] if match else d.me])
                if page.url!=url or result.get('error'):continue
                cards=result.get('cards',[])
                sig=(path,tuple(x['id'] for x in cards));k=len(cards)
                if sig!=last:
                    for x in cards:
                        d.put(x['id'],x['u'],date=date(x['id'],x.get('date')),target=user(x.get('target')),quote=uid(x.get('quote')))
            if d.dirty:d.save()
            if sig!=last or n:
                log(f'手动记录 · 本屏 {k} · 结构化 {n} · 索引 {len(d.rows)} · 名单按部分保存')
                debug.event('passive.saved',visible=k,structured=n,rows=len(d.rows))
            last=sig
        except Exception as e:
            if not temporary(e):raise
