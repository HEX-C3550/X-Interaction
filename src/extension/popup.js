async function refresh() {
  const {
    pending = 0, state = '未配对', autoNotifications = false, notificationOpened
  } = await chrome.storage.local.get(['pending', 'state','autoNotifications','notificationOpened'])
  const {autoFresh=false,freshStatus}=await chrome.storage.local.get(['autoFresh','freshStatus'])
  const fresh=document.querySelector('#autoFresh')
  fresh.checked=autoFresh
  fresh.disabled=false
  document.querySelector('#freshStatus').textContent=autoFresh?(freshStatus||'等待本人 X 页面和运行中的看板'):'已关闭'
  const toggle = document.querySelector('#autoNotifications')
  toggle.checked = autoNotifications
  toggle.disabled = false
  document.querySelector('#notificationStatus').textContent = !autoNotifications ? '自动打开已关闭' :
    notificationOpened ? '最近打开通知页 '+new Date(notificationOpened).toLocaleString() : '等待已登录的 X 页面出现未读角标'
  document.querySelector('div').textContent = state + ' · 待同步 ' + pending
}
document.querySelector('button').onclick = async () => {
  const input = document.querySelector('input[type=password]')
  await chrome.storage.local.set({
    token: input.value.trim()
  })
  input.value = ''
  await chrome.runtime.sendMessage({
    sync: true
  })
  refresh()
}
document.querySelector('#autoNotifications').onchange = e => chrome.storage.local.set({autoNotifications:e.target.checked}).then(refresh)
document.querySelector('#autoFresh').onchange=e=>chrome.storage.local.set({autoFresh:e.target.checked}).then(refresh)
refresh();
setInterval(refresh, 2000)
