(() => {
  const {
    parse,
    route,
    selector
  } = XParse
  let path = '',
    current, likesPanel, enabled = false,
    queue = [],
    timer
  let seen = new WeakMap()
  const send = msg => chrome.runtime.sendMessage(msg).catch(() => null)
  let handledBadge = ''
  function unreadBadge() {
    const link = document.querySelector('a[data-testid="AppTabBar_Notifications_Link"],nav a[href="/notifications"]')
    if (!link || link.origin !== location.origin) return ''
    const labels = [link, ...link.querySelectorAll('[aria-label]')].map(el=>el.getAttribute('aria-label')||'')
    for (const text of labels) {
      const count = text.match(/([1-9]\d*\+?)\s*(?:unread|new notification|条?未读|則?未讀|条新通知)/i)
      if (count) return count[1]
    }
    return [...link.querySelectorAll('span,div')].map(el=>el.textContent.trim()).find(v=>/^[1-9]\d*\+?$/.test(v)) || ''
  }
  function ownAccount() {
    const profile = document.querySelector('[data-testid=AppTabBar_Profile_Link],nav a[aria-label="Profile"],nav a[aria-label="个人资料"]')
    return profile?.origin===location.origin && profile.pathname.toLowerCase().replace(/\/$/, '') === '/xlocal_owner' &&
      !document.querySelector('[data-testid=challenge],[data-testid=loginButton],iframe[src*="captcha"]')
  }
  chrome.runtime.onMessage?.addListener((m, sender, reply)=>{
    if (!m.checkNotificationTab) return
    const untouched = document.hidden && location.href==='https://x.com/notifications#x-local-observe' && ownAccount()
    if (untouched) flush()
    reply({untouched})
  })

  async function flush() {
    clearTimeout(timer)
    if (queue.length) await send({
      records: queue.splice(0),
      page: current?.page
    })
  }

  let idleSteps=0,steps=0
  const freshNames=new Set()
  async function freshStep(m){
    const untouched=document.hidden && location.href===m.url && location.hash==='#x-local-fresh'
    if(!untouched)return {untouched:false}
    if(m.stop)return {untouched:true}
    if(m.finish && !ownAccount())return {untouched:true,blocked:true}
    if(document.querySelector('[data-testid=challenge],[data-testid=loginButton],iframe[src*="captcha"]') ||
      /rate limit exceeded|too many requests|verify you are human|超出请求限制|访问频率过高|请稍后重试|something went wrong/i.test(document.body.innerText.slice(0,2500)))return {untouched:true,blocked:true}
    if(!enabled || !ownAccount() || current?.owner!=='xlocal_owner' || path!==location.pathname)return {untouched:true}
    if(current.page==='with_replies'||current.page==='favorites'){
      scan(document.documentElement)
      await flush()
      return {untouched:true,done:++steps>=3 && !!document.querySelector('article time,[data-testid=tweet] time')}
    }
    if(current.page!=='likes')return {untouched:false}
    const zone=XParse.likeZone()
    if(!zone)return {untouched:true}
    const cells=[...zone.querySelectorAll(XParse.cells)]
    let first
    for(const cell of cells){
      if(XParse.parse(cell,current,zone)?.type==='likes'){
        first??=cell
        record(cell,zone)
      }
    }
    await flush()
    if(!first || zone.querySelector('[role=progressbar]'))return {untouched:true}
    if(freshNames.size>=m.count || m.finish || steps>=10)return {untouched:true,done:true}
    let box=first.parentElement
    while(box && box!==document.body && !(box.scrollHeight>box.clientHeight+1 && /auto|scroll|overlay/.test(getComputedStyle(box).overflowY))){
      if(box===zone && zone.matches('[role=dialog],[aria-modal=true]'))return {untouched:true,done:++idleSteps>=3}
      box=box.parentElement
    }
    if(!box||box===document.body)box=document.scrollingElement
    if(box.scrollTop+box.clientHeight>=box.scrollHeight-2)return {untouched:true,done:++idleSteps>=3}
    if(!document.hidden||location.href!==m.url||!ownAccount())return {untouched:false}
    idleSteps=0
    steps++
    box.scrollTop+=Math.max(1,Math.floor(box.clientHeight*.72))
    return {untouched:true}
  }
  chrome.runtime.onMessage?.addListener((m,sender,reply)=>{
    if(!m.freshStep)return
    freshStep(m).then(reply).catch(()=>reply({untouched:false}))
    return true
  })

  function record(el, zone) {
    if (!enabled || !current || location.pathname !== path || el.closest('nav,aside,[data-testid=DMDrawer],[data-testid=sidebarColumn]')) return
    if (!ownAccount()) return
    const row = parse(el, current, zone)
    if (!row) return
    if (row.type==='tweet' && ['home','profile','with_replies','status'].includes(current.page))
      XParse.attachParent(el,row)
    if (row.type === 'likes'){
      likesPanel?.add(row.author_handle)
      if(current.page==='likes')freshNames.add(row.author_handle)
    }
    const sig = JSON.stringify({
      ...row,
      observed_at: null
    })
    if (seen.get(el) === sig) return
    seen.set(el, sig);
    queue.push({
      ...row,
      page: current.page
    })
    if (queue.length >= 40) flush()
    else if (queue.length === 1) timer = setTimeout(flush, 80)
  }
  const io = new IntersectionObserver(entries => entries.forEach(x => {
    if (x.isIntersecting) record(x.target)
  }))

  function scan(node) {
    if (!node.matches) return
    const add = el => {
      record(el);
      if (el.isConnected) io.observe(el)
    }
    if (node.matches(selector)) add(node)
    node.querySelectorAll(selector).forEach(add)
  }
  new MutationObserver(ms => {
    if (!enabled || path !== location.pathname) return
    const dirty = new Set()
    for (const m of ms) {
      const card = (m.target.parentElement && m.target.nodeType === 3 ? m.target.parentElement : m.target).closest?.(selector)
      if (card){
        dirty.add(card)
        const outer=card.parentElement?.closest('article,[role=article],[data-testid=tweet]')
        if(outer)dirty.add(outer)
      }
      for (const node of m.addedNodes) scan(node)
      for (const node of m.removedNodes)
        if (node.matches) {
          io.unobserve(node);
          node.querySelectorAll(selector).forEach(x => io.unobserve(x))
        }
    }
    dirty.forEach(el=>record(el))
  }).observe(document.documentElement, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: ['data-testid','aria-pressed','href', 'datetime', 'aria-label', 'data-conversation-id', 'data-in-reply-to-status-id']
  })
  async function tick() {
    const next = location.pathname
    const ok = ownAccount()
    const r = route(next)
    const badge = ok && r && r.page!=='notifications' ? unreadBadge() : ''
    if (!badge) handledBadge=''
    const state = await send({
      page: ok ? r?.page || 'ignored' : 'AUTH_REQUIRED',
      unread: !!badge && badge!==handledBadge,
      freshReady: !!(ok && r && location.hash!=='#x-local-fresh' && location.hash!=='#x-local-observe'),
      ping: true
    })
    if (location.pathname !== next) return
    if (state?.notificationOpened) handledBadge=badge
    const on = !!(state?.enabled && ok && r && ownAccount())
    if (next !== path || on !== enabled) {
      flush();
      io.disconnect();
      seen = new WeakMap();freshNames.clear();steps=idleSteps=0;
      path = next;
      current = r;
      enabled = on
      likesPanel?.close()
      likesPanel = enabled && r.page === 'likes' ? createLikesPanel(path,record,row=>{queue.push(row);flush()}) : null
      if (enabled) scan(document.documentElement)
    }
    likesPanel?.update()
  }
  tick();
  setInterval(tick, 1200);
  addEventListener('pagehide', flush)
})()
