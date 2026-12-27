globalThis.XParse = (() => {
  const posts = 'article,[role=article],[data-testid=tweet]',
    cells = '[data-testid=UserCell],[role=listitem],[data-testid=cellInnerDiv],div[role=button],section ul > li',
    selector = posts + ',' + cells + ',[data-testid=notification]'
  const all = (e, s) => [...e.querySelectorAll(s)]

  function route(path) {
    if (/^\/(?:xlocal_owner|i\/history)\/likes\/?$/i.test(path))return {owner:'xlocal_owner',page:'favorites'}
    if (/^\/notifications(?:\/(?:all|verified|mentions))?\/?$/i.test(path)) return {owner:'notifications',page:'notifications'}
    const m = path.toLowerCase().match(/^\/(\w{1,15}|i\/web)(?:\/(with_replies|followers|following|status\/(\d+)(\/likes)?))?\/?$/)
    if (!m || /^(messages|chat|compose|settings|account|login|explore|i)$/.test(m[1]) && !m[3]) return null
    return {
      owner: m[1],
      page: m[4] ? 'likes' : m[3] ? 'status' : m[2] || (['home', 'notifications'].includes(m[1]) ? m[1] : 'profile'),
      id: m[3]
    }
  }

  function structure(e, depth = 0) {
    if (depth > 8) return ''
    const tag = /^(ARTICLE|DIV|SPAN|A|TIME|SECTION|IMG|BUTTON|UL|LI)$/.test(e.tagName) ? e.tagName.toLowerCase() : 'div'
    let attrs = ''
    for (const key of ['role', 'data-testid']) {
      const v = e.getAttribute(key)
      if (v && /^(tweet|tweetText|UserCell|User-Name|cellInnerDiv|reply|like|retweet|article|link|group|listitem|button|notification|region|quoteTweet)$/.test(v)) attrs += ' ' + key + '="' + v + '"'
    }
    if (tag === 'a') attrs += ' data-path="' + (e.pathname?.includes('/status/') ? 'status' : 'other') + '"'
    if (tag === 'time' && e.hasAttribute('datetime')) attrs += ' datetime="redacted"'
    return '<' + tag + attrs + '>' + [...e.children].slice(0, 8).map(x => structure(x, depth + 1)).join('') + '</' + tag + '>'
  }

  const likeTitle = /^(?:likes|liked by|点赞|喜欢|喜歡|按讚|赞|点赞用户|喜欢这条帖子的用户|赞过的人|点赞的人|获赞|gefällt mir|„gefällt mir“[–-]?angaben)\s*(?:[·(（]?\s*[\d.,]+[)）]?)?\s*$/im
  function likeZone() {
    const dialogs = all(document,'[role=dialog],[aria-modal=true]').filter(x=>x.getClientRects().length)
    const roots = dialogs.length ? [dialogs.at(-1)] : all(document,'[data-testid=primaryColumn],main,[role=main],[role=region]')
    return roots.find(x => {
      if (x.querySelector(posts)) return false
      const headings = all(x,'h1,h2,[role=heading]').map(h=>h.innerText)
      const label = (x.getAttribute('aria-label')||'').replace(/^.*?[:：]\s*/,'')
      const tab = all(x,'a[href]').find(a=>a.origin===location.origin && a.pathname.replace(/\/$/,'')===location.pathname.replace(/\/$/,'') && a.pathname.endsWith('/likes'))
      if (tab && x.querySelector('section ul > li a[href]')) return true
      return [label,...headings,(x.innerText||'').slice(0,120)].some(t=>likeTitle.test(t)) ||
        (dialogs.length && x.querySelector('[data-testid=UserCell]') && !headings.length && !x.querySelector('input,textarea'))
    })
  }
  function parse(e, r, zoneHint) {
    const stats = {},
      observed_at = new Date().toISOString()
    const test = (k, x) => (stats[k] = !!x, x)
    if(r.page==='favorites' && (!e.matches(posts) || e.closest('[data-testid=placementTracking],[role=complementary],[data-testid=sidebarColumn]')))return
    const notification = r.page==='notifications' && (
      e.matches('[data-testid=notification]') ||
      (e.matches('article,[role=article],[data-testid=cellInnerDiv]') &&
        !e.matches('[data-testid=tweet]') && !e.querySelector('[data-testid=notification]') && (!e.querySelector('[data-testid=User-Name]') || !!e.querySelector('[data-testid=tweet]')) &&
        !e.closest('[data-testid=notification]') && (e.matches('article,[role=article]') || !e.querySelector(posts))))
    if ((!notification && e.parentElement?.closest(posts)) || e.closest('[data-testid=quoteTweet],aside,nav,[data-testid=DMDrawer]')) return
    if (r.page==='notifications' && !notification && (e.closest('[data-testid=notification]') || e.querySelector('[data-testid=notification]'))) return
    if (r.page === 'likes' && (e.matches(posts) || !(zoneHint || likeZone())?.contains(e))) return
    if (!notification && e.matches('div[role=button]') && !e.matches('[data-testid=UserCell]') && (r.page!=='likes'||e.closest('[data-testid=UserCell]')||e.querySelector('[data-testid=UserCell]'))) return
    if (!notification && e.matches('[data-testid=cellInnerDiv]') && (r.page!=='likes'||e.querySelector('[data-testid=UserCell],[role=listitem]'))) return
    const links = all(e, 'a[href]').filter(x => x.origin === location.origin)
    const profile = test('profile', links.find(x => /^\/\w{1,15}\/?$/.test(x.pathname)))
    const handles = !profile && r.page==='likes' && e.matches('li,[data-testid=UserCell]') ?
      [...new Set((e.innerText||'').split(/\s+/).filter(t=>/^@\w{1,15}$/.test(t)))] : []
    const handle = profile?.pathname.split('/')[1].toLowerCase() || (handles.length===1 ? handles[0].slice(1).toLowerCase():undefined)
    const names=[e.querySelector('[data-testid="User-Name"]'),...links.filter(a=>profile && a.pathname===profile.pathname)]
      .map(a=>a?.innerText?.trim().split('\n')[0].trim()).filter(t=>t && t.toLowerCase()!=='@'+handle)
    const buttons=e.matches('[data-testid=UserCell]') ? [...e.querySelectorAll('[data-testid]')]
      .map(a=>a.dataset.testid.match(/^(\d+)-(?:un)?follow$/)?.[1]).filter(Boolean) : []
    const bio = {
      display_name: names[0]?.slice(0,100),
      avatar_url: e.querySelector('img[src*="/profile_images/"]')?.src,
      author_id: e.dataset.userId || (buttons.length===1 ? buttons[0] : undefined),
      observed_at
    }
    if (notification) {
      const embedded='[data-testid=tweetText],[data-testid=quoteTweet],[data-testid=tweet]'
      const outside=a=>!a.closest(embedded)
      const direct=links.filter(outside)
      const profiles=direct.filter(a=>/^\/\w{1,15}\/?$/.test(a.pathname) && !/^\/(?:i|home|notifications|explore|settings|messages|xlocal_owner)\/?$/i.test(a.pathname))
      const actors=new Set(profiles.map(a=>a.pathname.split('/')[1].toLowerCase()))
      const header=e.cloneNode(true)
      header.querySelectorAll(embedded).forEach(n=>n.remove())
      const text=(header.textContent||'').replace(/\s+/g,' ').slice(0,300)
      if(!/liked your (?:post|reply|tweet)|(?:点赞|赞|讚|喜欢|喜歡|按讚)了?你(?:的|發佈的)|對你的.*按讚/i.test(text))return
      if(actors.size!==1 || /others|其他|等人|等\s*\d+\s*人|另外|以及|and \d+|还有|還有/i.test(text))return
      const outer=e.closest('a[href]')
      const sources=outer?.origin===location.origin?[outer,...links]:links
      const targets=sources.filter(a=>!a.closest('[data-testid=tweetText],[data-testid=quoteTweet]') &&
        (outside(a)||a.querySelector('time'))).map(a=>a.pathname.match(/^\/(xlocal_owner|i\/web|i)\/status\/([1-9]\d{0,18})(?:\/likes)?\/?$/i)).filter(Boolean)
      if(new Set(targets.map(m=>m[2])).size!==1 || direct.some(a=>/^\/\w+\/status\/\d+/.test(a.pathname) && !/^\/(xlocal_owner|i)\//i.test(a.pathname)))return
      const actor=profiles[0]
      return {
        type:'likes', tweet_id:targets[0][2], author_handle:[...actors][0],
        notification_owner:'xlocal_owner',
        notification_reply:/liked your reply|你的(?:回复|回覆)/i.test(text),
        display_name:actor.innerText?.trim().slice(0,100)||undefined,
        avatar_url:actor.querySelector('img[src*="/profile_images/"]')?.src,
        observed_at, stats
      }
    }
    if (!e.matches(posts)) {
      if (!['followers', 'following', 'likes'].includes(r.page) || !handle || e.closest(posts) || e.querySelector(posts) || e.closest('aside,nav,[data-testid=sidebarColumn]')) return
      if (!test('container', e.closest('[role=dialog],[aria-modal=true],main,[role=main],[role=region],[data-testid=primaryColumn]'))) return
      const zone = e.closest('section,[role=region],[aria-label]')
      if (/who to follow|推荐关注|你可能喜欢|you might like/i.test(zone?.getAttribute('aria-label') || '')) return
      if (r.page !== 'likes' && r.owner !== 'xlocal_owner') return
      if (e.closest('[data-testid=placementTracking],[role=complementary]') || /^(who to follow|推荐关注|你可能会喜欢|wem folgen)/i.test(e.closest('section')?.innerText?.trim()||'')) return
      if (!e.matches('[data-testid=UserCell]') && !e.innerText.toLowerCase().includes('@' + handle)) return
      return {
        type: r.page,
        author_handle: handle,
        tweet_id: r.id,
        ...bio,
        stats
      }
    }
    test('article', e.matches('article'));
    test('role', e.matches('[role=article]'));
    test('testid', e.matches('[data-testid=tweet]'))
    const time = test('time', all(e, 'time[datetime]').find(t => !t.closest('[data-testid=quoteTweet],div[role=link],[data-testid=tweetText]')))
    const status = a => a?.origin === location.origin && a.pathname.match(/^\/(\w{1,15}|i\/web)\/status\/(\d+)\/?$/i)
    const inQuote = a => a?.closest('[data-testid=quoteTweet],div[role=link]')
    const timed = time?.closest('a')
    let m = test('permalink', !inQuote(timed) && status(timed))
    const candidates = links.filter(a => !inQuote(a) && !a.closest('[data-testid=tweetText]')).map(status).filter(x => x && x[1].toLowerCase() === handle)
    if (!m && new Set(candidates.map(x => x[2])).size === 1) m = candidates[0]
    if (!m && r.page === 'status' && handle === r.owner && time && !timed && e.querySelector('[data-testid=tweetDetail],[data-testid=tweetSource]')) m = ['', handle, r.id]
    if (!m) return {
      type: 'failure',
      stats,
      sample: structure(e).slice(0, 10000)
    }
    const quote = links.find(a => inQuote(a) && status(a) && status(a)[2] !== m[2])
    const text = (e.innerText || '').split(e.querySelector('[data-testid=tweetText]')?.innerText || '\0')[0]
    const target = test('text', text.match(/(?:^|\n)(?:Replying to|回复|回覆)\s*@(\w{1,15})\b/i)?.[1])
    const aria = test('aria', e.querySelector('[role=group][aria-label]')?.getAttribute('aria-label'))

    function count(key, labels) {
      const el = e.querySelector('[data-testid=' + key + '],[data-testid=un' + key + ']')
      const s = el?.getAttribute('aria-label') || (key==='like'?actions[0]?.getAttribute('aria-label'):'') || aria || ''
      const n = s.match(new RegExp('(?:^|\\s)([0-9,]+)\\s*(?:' + labels + ')', 'i'))?.[1] || el?.innerText?.trim()
      return n && /^\d+(,\d{3})*$/.test(n) ? Number(n.replaceAll(',', '')) : null
    }
    // Only the outer card's own action is evidence. A quoted or recommended
    // post and the page's public like count cannot establish a personal like.
    function belongsToPost(button){
      if(button.closest('[data-testid=quoteTweet],div[role=link],[data-testid=tweetText]'))return false
      const inner=button.closest(posts)
      if(inner===e)return true
      // X history uses a role=article wrapper around the actual article.
      if(!inner || !e.contains(inner))return false
      return links.some(a=>inner.contains(a) && !inQuote(a) && !a.closest('[data-testid=tweetText]') &&
        status(a)?.[2]===m[2])
    }
    const actions=all(e,'[data-testid=like],[data-testid=unlike],button[aria-pressed],[role=button][aria-pressed]').filter(a=>
      (['like','unlike'].includes(a.dataset.testid) ||
        /(?:^|[。.!，,\s])(?:已点赞|已點讚|已按讚|已喜歡|已喜欢|取消点赞|取消赞|取消喜歡|取消讚|liked|unlike|likes?|次点赞|次點讚)(?:$|[。.!，,\s])/i.test(a.getAttribute('aria-label')||'')) &&
      belongsToPost(a))
    const personalLike=actions.length===1 && (actions[0].dataset.testid==='unlike' || actions[0].getAttribute('aria-pressed')==='true')
    const row = {
      ...bio,
      liked_by_me:personalLike,
      type: 'tweet',
      tweet_id: m[2],
      author_handle: /^i(\/web)?$/.test(m[1]) ? handle : m[1].toLowerCase(),
      created_at: (time && (!timed || status(timed)?.[2]===m[2]) ? time.getAttribute('datetime') : null) ||
        links.find(a=>!a.closest('[data-testid=quoteTweet],[data-testid=tweetText]') && status(a)?.[2]===m[2] && a.querySelector('time[datetime]'))?.querySelector('time').getAttribute('datetime'),
      parent_tweet_id: e.dataset.inReplyToStatusId,
      conversation_id: e.dataset.conversationId,
      quoted_tweet_id: quote ? status(quote)[2] : undefined,
      reply_target: target,
      like_count: count('like', 'likes?|个赞|次点赞'),
      reply_count: count('reply', 'repl(?:y|ies)|条回复'),
      repost_count: count('retweet', 'reposts?|次转帖'),
      stats
    }
    row.post_type = row.parent_tweet_id || target ? 'reply' : row.quoted_tweet_id ? 'quote' : row.conversation_id === row.tweet_id ? 'root' : null
    row.missing = {}
    for (const k in row)
      if (row[k] == null || row[k] === '') {
        row[k] = null;
        row.missing[k] = 'DOM_NOT_CONFIRMED'
      }
    return row
  }
  function attachParent(card,row,read) {
    if(row?.type!=='tweet'||row.parent_tweet_id||!card.isConnected)return row
    const parents=new Set()
    const add=(id,parent)=>{
      if(id===row.tweet_id && /^[1-9]\d{0,21}$/.test(parent) && BigInt(parent)<BigInt(id))parents.add(parent)
    }
    if(read){
      const pair=read(card)
      if(pair)add(pair.id,pair.parent)
    }else{
      const receive=e=>{
        if(e.target!==card||typeof e.detail!=='string'||!/^\d{1,22}:\d{1,22}$/.test(e.detail))return
        add(...e.detail.split(':'))
      }
      card.addEventListener('xlocal-card-result',receive)
      try{card.dispatchEvent(new CustomEvent('xlocal-card-query'))}
      finally{card.removeEventListener('xlocal-card-result',receive)}
    }
    if(parents.size===1){
      row.parent_tweet_id=[...parents][0]
      row.parent_evidence='rendered.reply_to_results'
      row.post_type='reply'
      // The first mention may be a different participant in a group thread.
      row.reply_target=null
      delete row.missing.parent_tweet_id
      delete row.missing.post_type
    }
    return row
  }
  return {
    parse,attachParent,
    route,
    selector, likeZone, cells, structure
  }
})()
