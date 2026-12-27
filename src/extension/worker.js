const db = new Promise((resolve, reject) => {
  const req = indexedDB.open('x5', 1)
  req.onupgradeneeded = () => req.result.createObjectStore('pending', {
    keyPath: 'key'
  })
  req.onsuccess = () => resolve(req.result);
  req.onerror = () => reject(req.error)
})
async function transaction(fn) {
  const tx = (await db).transaction('pending', 'readwrite'),
    store = tx.objectStore('pending')
  return new Promise((ok, fail) => {
    const result = fn(store);
    tx.oncomplete = () => ok(result?.result);
    tx.onabort = () => fail(tx.error)
  })
}

function cache(rows) {
  return transaction(s => {
    for (const r of rows) {
      const key = [r.type, r.tweet_id, r.type === 'tweet' ? '' : r.author_handle, r.type === 'failure' || r.page==='favorites' ? r.page : ''].join(':')
      const read = s.get(key)
      read.onsuccess = () => {
        const old = read.result?.row || {}
        const row = {
          ...old,
          ...Object.fromEntries(Object.entries(r).filter(([k, v]) => v != null || old[k] == null))
        }
        if (row.missing)
          for (const k in row.missing)
            if (row[k] != null) delete row.missing[k]
        s.put({
          key,
          row,
          rev: crypto.randomUUID()
        })
      }
    }
  })
}
let busy = false,
  last = 0,
  page = 'idle'
let healthyAt = 0, checkingNotifications = false, notificationTab = null
if(typeof importScripts==='function')importScripts('fresh.js')
// Only close the temporary tab we opened, and relinquish it if the user activates it.
chrome.tabs?.onActivated.addListener(({tabId})=>{
  if (notificationTab===tabId) notificationTab=null
})
chrome.tabs?.onRemoved.addListener(id=>{
  if (notificationTab===id) notificationTab=null
})
async function finishNotifications(id) {
  if (notificationTab!==id) return
  try {
    const result=await chrome.tabs.sendMessage(id,{checkNotificationTab:true})
    const tab=await chrome.tabs.get(id)
    if (result?.untouched && notificationTab===id && !tab.active && !tab.pinned) await chrome.tabs.remove(id)
  } catch {
    // Closed, navigated away or no content script. Never close an unverified tab.
  } finally {
    if (notificationTab===id) notificationTab=null
  }
}
async function checkNotifications(sender, settings) {
  if (!sender.tab || sender.frameId!==0 || !sender.url?.startsWith('https://x.com/') ||
      !settings.token || settings.task!=='running' || settings.autoNotifications!==true ||
      Date.now()-healthyAt>15000 || checkingNotifications) return false
  if (notificationTab!==null) return true
  if (Date.now()-(settings.notificationOpened||0)<60000) return false
  checkingNotifications=true
  try {
    const tab=await chrome.tabs.create({windowId:sender.tab.windowId,active:false,url:'https://x.com/notifications#x-local-observe'})
    notificationTab=tab.id
    setTimeout(()=>finishNotifications(tab.id),15000)
    // A grouped alert may omit the permalink. Bring the next count check forward.
    await chrome.storage.local.set({notificationOpened:Date.now(),profileDue:Math.min(settings.profileDue||0,Date.now()+90000)})
    return true
  } finally {
    checkingNotifications=false
  }
}
async function avatar(row) {
  if (!/^https:\/\/pbs\.twimg\.com\/profile_images\/[\w./-]+$/.test(row.avatar_url)) return
  try {
    const res = await fetch(row.avatar_url, {
      credentials: 'omit',
      redirect: 'error',
      signal: AbortSignal.timeout(2500)
    })
    const blob = await res.blob()
    if (!res.ok || blob.size > 120000 || !/^image\/(png|jpeg|webp|gif)$/.test(blob.type)) return
    const bytes = new Uint8Array(await blob.arrayBuffer())
    let data = ''
    for (let i = 0; i < bytes.length; i += 8192) data += String.fromCharCode(...bytes.slice(i, i + 8192))
    row.image = 'data:' + blob.type + ';base64,' + btoa(data)
  } catch {}
}
async function sync(force = false) {
  if (busy || !force && Date.now() - last < 2500) return
  busy = true;
  last = Date.now()
  const local = chrome.storage.local
  try {
    const {
      token
    } = await local.get('token')
    if (!token) return
    const rows = await transaction(s => s.getAll(null, 100))
    const pending = await transaction(s => s.count())
    await local.set({
      pending
    })
    const pictures = new Map(rows.filter(x => x.row.avatar_url).map(x => [x.row.avatar_url, x.row]))
    await Promise.all([...pictures.values()].slice(0, 12).map(avatar))
    const res = await fetch('http://127.0.0.1:8765/sync', {
      method: 'POST',
      headers: {
        'X-Owner':'xlocal_owner', 'X-Pair': token,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        page,
        pending,
        records: rows.map(x => x.row)
      }),
      signal: AbortSignal.timeout(20000)
    })
    if (!res.ok) throw Error(String(res.status))
    const {
      ack,
      task
    } = await res.json()
    healthyAt=task==='running' ? Date.now() : 0
    if (ack) await transaction(s => {
      for (const {
          key,
          rev
        }
        of rows) {
        const req = s.get(key);
        req.onsuccess = () => {
          if (req.result?.rev === rev) s.delete(key)
        }
      }
    })
    await local.set({
      task,
      pending: await transaction(s => s.count()),
      state: '已连接 · ' + task
    })
    if (ack && pending > rows.length) setTimeout(() => sync(true), 400)
  } catch (e) {
    healthyAt=0
    await local.set({
      state: e.message === '403' ? '配对失败' : '离线缓存 · ' + e.message
    })
  } finally {
    busy = false
  }
}
chrome.runtime.onMessage.addListener((m, s, reply) => {
  ;
  (async () => {
    if (m.page) page = m.page
    const settings = await chrome.storage.local.get(['task','token','autoNotifications','notificationOpened','autoFresh','profileDue'])
    const {task,token} = settings
    if (m.records && token && task==='running') await cache(m.records)
    if (m.sync) await sync(true)
    else sync()
    const notificationOpened = m.ping && m.unread && await checkNotifications(s,settings).catch(()=>false)
    if(m.ping && m.freshReady && !notificationOpened && typeof freshCheck==='function')freshCheck(s,settings).catch(()=>{})
    reply({
      notificationOpened,
      enabled: !!token && task === 'running'
    })
  })().catch(() => reply({
    enabled: false
  }))
  return true
})
chrome.alarms.create('retry', {
  periodInMinutes: 1
})
chrome.alarms.onAlarm.addListener(() => sync(true))
