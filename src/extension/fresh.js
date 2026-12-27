// Runs in the extension service worker. Only manage inactive tabs created here.
let freshBusy = false, freshTab = null, nextPoll = 0
chrome.tabs.onActivated.addListener(({tabId})=>{if(freshTab===tabId)freshTab=null})
chrome.tabs.onRemoved.addListener(id=>{if(freshTab===id)freshTab=null})

async function freshCheck(sender,settings) {
  const local=chrome.storage.local
  if(freshBusy || Date.now()<nextPoll || settings.autoFresh!==true ||
    !settings.token || settings.task!=='running' || Date.now()-healthyAt>15000 ||
    !sender.tab || sender.frameId!==0 || !sender.url?.startsWith('https://x.com/') ||
    sender.tab.incognito || notificationTab!==null || checkingNotifications) return
  freshBusy=true
  nextPoll=Date.now()+30000
  try {
    const {freshDue=0,profileDue=0,favoritesDue=0,pending=0}=await local.get(['freshDue','profileDue','favoritesDue','pending'])
    if(Date.now()<freshDue || pending) return
    const profile=Date.now()>=profileDue
    const favorites=!profile && Date.now()>=favoritesDue
    const res=await fetch('http://127.0.0.1:8765/sync',{
      method:'POST',headers:{'X-Owner':'xlocal_owner','X-Pair':settings.token,'Content-Type':'application/json'},
      body:JSON.stringify({page,records:[],pending,claimFresh:!profile&&!favorites}),signal:AbortSignal.timeout(10000)
    })
    if(!res.ok)return
    const {task,fresh}=await res.json()
    if(task!=='running'||(!profile&&!favorites&&!/^[1-9]\d{0,18}$/.test(fresh?.id)))return
    const path=favorites?'/i/history/likes':profile?'/XLOCAL_OWNER/with_replies':'/XLOCAL_OWNER/status/'+fresh.id+'/likes'
    const url='https://x.com'+path+'#x-local-fresh'
    const tab=await chrome.tabs.create({active:false,windowId:sender.tab.windowId,url})
    freshTab=tab.id
    await local.set({freshDue:Date.now()+60000,...(profile?{profileDue:Date.now()+600000}:favorites?{favoritesDue:Date.now()+600000}:{}),
      freshStatus:favorites?'正在同步我的喜欢':profile?'正在检查近期帖子':'正在补采点赞名单'})
    let result=null, done=false
    for(let n=0;n<16 && freshTab===tab.id;n++){
      await new Promise(resolve=>setTimeout(resolve,2500))
      if(freshTab!==tab.id)break
      const state=await local.get(['task','autoFresh','token'])
      const stop=state.task!=='running'||state.autoFresh!==true||!state.token||Date.now()-healthyAt>15000
      const info=await chrome.tabs.get(tab.id)
      if(info.active||info.pinned||freshTab!==tab.id)break
      result=await chrome.tabs.sendMessage(tab.id,{freshStep:true,url,stop,count:fresh?.count,finish:n===15}).catch(()=>null)
      if(result?.blocked){
        await local.set({freshDue:Date.now()+1800000,freshStatus:'页面受限或需要验证，暂停 30 分钟'})
        break
      }
      if(stop||result?.done||result?.untouched===false){
        done=!!result?.done
        break
      }
    }
    if(!result)await local.set({freshDue:Date.now()+1800000,freshStatus:'页面未响应，请检查登录状态，暂停 30 分钟'})
    else if(!result.blocked)await local.set({freshStatus:done?(favorites?'已检查我的喜欢':profile?'已检查近期帖子':'已读取可见名单'):'已停止或未识别页面'})
    if(freshTab===tab.id && result?.untouched){
      const info=await chrome.tabs.get(tab.id)
      if(!info.active&&!info.pinned&&freshTab===tab.id)await chrome.tabs.remove(tab.id)
    }
  } catch {
    await local.set({freshStatus:'后台检查中断，稍后再试',freshDue:Date.now()+300000})
  } finally {
    freshTab=null
    freshBusy=false
  }
}
