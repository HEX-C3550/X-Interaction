// These counters use a read-only local endpoint, independent of paid previews.
const progressCache=new Map()
let fetchingProgress=false, progressTimer, rerunProgress=false, lastBatch=''
function progressPanel(){
  return panel('<div class="progressHead"><h2>各任务进度</h2>'+btn('refreshProgress','刷新本地进度')+'</div><div id=collectionProgress aria-live=polite>正在核对本地记录…</div>')
}
function progressQuery(){
  const prefix=view==='paid'?'x':'auto'
  const {start,end}=readCollectionDates(prefix)
  const skip=$('#'+prefix+'Skip').value
  return new URLSearchParams({kind:view,start,end,skip}).toString()
}
function progressHTML(data,query){
  const params=new URLSearchParams(query)
  const paid=params.get('kind')==='paid'
  const modes=paid?apiModes:webModes
  const from=params.get('start'), to=params.get('end')
  const period=(from||to)?(from||'默认起点')+' 至 '+(to||'最新')+'（UTC）':'全部时间'
  const fmt=(n,unit)=>n==null?'未知':n.toLocaleString('zh-CN')+' '+unit
  const common='<h3>跨渠道进度 · 按帖子去重</h3><div class="progressScroll"><table class="progressTable sharedProgress"><thead><tr>'+
    ['任务','已完成 / 已知','实际缺口','暂不可查','网页可查','API 可查','说明'].map(t=>'<th>'+t+'</th>').join('')+
    '</tr></thead><tbody>'+data.shared.map(r=>'<tr><td>'+esc(r.name)+'</td>'+
      ['done','gap','blocked','web','api'].map(k=>'<td>'+esc(r[k].toLocaleString('zh-CN'))+'</td>').join('')+'<td>'+esc(r.note)+'</td></tr>').join('')+
    '</tbody></table></div><p>缺口按帖子数统计。名单仅计已知有赞且未补齐的帖子，赞数未知、冲突另列。达到已知赞数或 API 读到末页即跳过，赞数增长且仍有缺口才复查。两个渠道的可查范围有重叠，不要相加。</p>'
  return '<p>'+esc(period)+' · 本地统计 '+esc(new Date(data.time).toLocaleTimeString())+
    ' · 按上方起止日期与单赞规则统计，忽略最近天数、单帖、指定账号及本批上限。</p>'+
    common+'<details id=jobDetails><summary>查看全部'+(paid?' API ':'网页')+'任务明细</summary>'+
    '<div class="progressScroll"><table class="progressTable"><thead><tr><th>任务</th><th>已采集 / 已知</th><th>本渠道待查</th><th>统计口径</th></tr></thead><tbody>'+
    data.rows.map(r=>'<tr data-mode="'+esc(r.mode)+'"><td>'+esc(modes[r.mode]||r.mode)+'</td><td>'+esc(fmt(r.done,r.unit))+'</td><td><strong>'+esc(fmt(r.left,r.unit))+'</strong></td><td>'+esc(r.note)+'</td></tr>').join('')+
    '</tbody></table></div><p>已知数据包含存档及其他来源。待查数按当前补采规则计算，冷却中的记录可能稍后重新出现。已读页面可能需复查，不能直接相加。未知表示没有可靠总数。</p></details>'
}
function setProgress(box,html){
  const open=box.querySelector('#jobDetails')?.open
  box.innerHTML=html
  if(open&&box.querySelector('#jobDetails'))box.querySelector('#jobDetails').open=true
}
function showProgress(force=false){
  const box=$('#collectionProgress')
  if(!box)return
  let query
  try{query=progressQuery()}catch(e){box.textContent=e.message;return}
  const cache=progressCache.get(query)
  if(cache)setProgress(box,cache.html)
  const task=statusData.automatic||{}
  const batch=view==='tasks'?task.state:''
  if(lastBatch!==batch&&['finished','stopped','paused','no_candidates','SERVER_HTTP_429'].includes(batch))force=true
  lastBatch=batch
  if(!force&&cache&&(Date.now()-cache.at<5000||Date.now()-cache.at<30000&&cache.revision===statusData.revision))return
  if(fetchingProgress){rerunProgress ||= force;return}
  fetchingProgress=true
  const revision=statusData.revision
  if(!cache)box.textContent='正在核对本地记录…'
  api('collection-progress?'+query).then(data=>{
    const html=progressHTML(data,query)
    if(progressCache.size>8)progressCache.clear()
    progressCache.set(query,{html,at:Date.now(),revision})
    if($('#collectionProgress')&&progressQuery()===query)setProgress($('#collectionProgress'),html)
  }).catch(e=>{
    if($('#collectionProgress'))$('#collectionProgress').textContent='本地进度暂不可用，'+e.message
    progressCache.set(query,{revision,html:'本地进度暂不可用，可点刷新重试。',at:Date.now()})
  }).finally(()=>{
    fetchingProgress=false
    const forceAgain=rerunProgress
    rerunProgress=false
    if($('#collectionProgress'))showProgress(forceAgain)
  })
}
document.addEventListener('change',e=>{
  if(!/^(auto|x)(Start|End|Skip)$/.test(e.target.id))return
  clearTimeout(progressTimer)
  progressTimer=setTimeout(()=>showProgress(),300)
})
setInterval(()=>{if(!document.hidden&&$('#collectionProgress'))showProgress()},15000)
