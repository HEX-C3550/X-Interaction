// An explicit, per-tab control. Never click a social action or navigate to another post.
globalThis.createLikesPanel = (path, record, failure) => {
  const panel = document.createElement('div')
  panel.id = 'x5-likes'
  panel.style.cssText = 'position:fixed;bottom:18px;right:16px;z-index:2147483647'
  const root = panel.attachShadow({mode:'open'})
  root.innerHTML = '<style>section{font:14px/1.6 system-ui;color:#eef9ff;background:#102338;padding:12px 16px;border:1px solid #47718c;border-radius:14px;box-shadow:0 6px 24px #0003}button{background:#23435b;color:#8ef6dd;border:0;border-radius:7px;padding:8px;margin:6px 5px 0 0;cursor:pointer}button:disabled{opacity:.5}small{display:block;color:#b9d1e6}</style><section>点赞名单 · 本次识别 <b>0</b> 人<small></small><button>下一屏</button><button>缓慢滚动 10 屏</button><button>收起</button></section>'
  document.body.append(panel)
  const [next,auto,fold] = root.querySelectorAll('button')
  const note = root.querySelector('small'), names = new Set()
  let zone, timer, steps = 0, misses = 0, reported = false, hint = ''
  function stop(reason) {
    clearInterval(timer)
    timer = null
    auto.textContent = '缓慢滚动 10 屏'
    next.disabled = false
    hint = reason
    note.textContent = reason
  }
  function blocked() {
    return document.hidden || location.pathname !== path ||
      !!document.querySelector('[data-testid=challenge],[data-testid=loginButton],iframe[src*="captcha"]') ||
      /rate limit exceeded|too many requests|verify you are human|something went wrong|超出请求限制|访问频率过高|出了点问题|请稍后重试/i.test((zone||document.body).innerText.slice(0,2500))
  }
  function update() {
    const current = XParse.likeZone()
    if (zone !== current) {
      if (timer) stop('名单已切换')
      zone = current
      hint = ''
    }
    const cells = [...(zone?.querySelectorAll(XParse.cells)||[])].filter(x=>x.getClientRects().length)
    if (misses || !names.size) for (const cell of cells) record(cell,zone)
    const row = cells.find(x=>XParse.parse(x,XParse.route(path),zone)?.type==='likes')
    if (!row || blocked()) {
      stop(blocked() ? '已暂停，请检查页面或验证提示' : '未识别名单，请确认已打开点赞用户列表')
      next.disabled = auto.disabled = true
      if (!row && ++misses>=4 && !reported && !document.hidden) {
        const sample = zone || document.querySelector('[role=dialog], [aria-modal=true], [data-testid=primaryColumn], main')
        if (sample) {
          failure({type:'failure',page:'likes',stats:{container:!!zone,profile:false},sample:XParse.structure(sample).slice(0,10000)})
          reported = true
        }
      }
      return
    }
    misses = 0
    if (auto.disabled) hint = ''
    auto.disabled = false
    next.disabled = !!timer
    note.textContent = hint || '可在名单内滚轮浏览 · 仅统计已显示账号'
    return row
  }
  function advance() {
    const row = update()
    if (!row) return
    if (zone.querySelector('[role=progressbar]')) return stop('正在加载，请等待后继续')
    let box = row.parentElement
    while (box && box!==document.body && !(box.scrollHeight>box.clientHeight+1 && /auto|scroll|overlay/.test(getComputedStyle(box).overflowY))) {
      if (box===zone && zone.matches('[role=dialog],[aria-modal=true]')) return stop('名单没有可滚动区域，可能只有一屏')
      box = box.parentElement
    }
    if (!box || box===document.body) box = document.scrollingElement
    if (box.scrollTop+box.clientHeight>=box.scrollHeight-2) return stop('已到当前底部，未确认全部加载')
    box.scrollBy({top:Math.max(1,Math.floor(box.clientHeight*.72)),behavior:'smooth'})
    hint = timer ? '已滚动 '+(++steps)+' / 10 屏' : '已向下滚动一屏'
    note.textContent = hint
    if (timer && steps>=10) stop('本轮结束，可按需继续')
  }
  next.onclick = e=>{ if(e.isTrusted) advance() }
  auto.onclick = e=>{
    if(!e.isTrusted)return
    if(timer)return stop('已停止滚动')
    steps = 0
    auto.textContent = '停止滚动'
    timer = setInterval(advance,2600)
    advance()
  }
  fold.onclick = ()=>{
    stop('')
    next.hidden = auto.hidden = note.hidden = !next.hidden
    fold.textContent = next.hidden ? '展开' : '收起'
  }
  const pause = ()=>stop('已停止滚动')
  document.addEventListener('visibilitychange',pause)
  return {
    add(name) {names.add(name); root.querySelector('b').textContent = names.size},
    update,
    close() {pause();document.removeEventListener('visibilitychange',pause);panel.remove()}
  }
}
