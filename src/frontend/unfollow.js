let reviewList=[], reviewTicket='', reviewActionType='unfollow', dismissedReview=false, reviewSingle=false
const relationTitle=a=>a==='removeFollower'?'移除关注者':'取消关注'
function reviewStatus(){
  const box=$('#reviewProgress'),r=statusData.unfollowReview
  if(!box||!r)return
  const active=r.phase==='active'
  const title={limit:'已达到本地每日上限',finished:'已结束',interrupted:'核验中断',stopped:'已停止',active:'复核中'}[r.phase]
  if(active)dismissedReview=false
  box.hidden=!active&&(dismissedReview||view!=='fans')
  box.innerHTML='<strong>'+relationTitle(r.action)+' · '+esc(title)+'</strong>　共 '+r.total+' 人，已确认 '+r.confirmed+' 人，跳过 '+r.skipped+' 人，剩余 '+(r.total-r.confirmed-r.skipped)+' 人。'+
    (active?esc(states[statusData.social]||'准备中')+btn('stopUnfollowReview','停止批次'):(r.phase==='interrupted'?esc(states[statusData.social]||'请核对 X 页面'):'')+btn('dismissReview','关闭提示'))
}
function reviewCount(){
  const inputs=[...document.querySelectorAll('#reviewList input:checked')]
  $('#reviewCount').textContent='已勾选 '+inputs.length+' 人'
  const start=$('#detail [data-op=startReview]')
  start.disabled=!inputs.length
  start.textContent=(reviewActionType==='removeFollower'?'确认风险并自动移除':'确认风险并自动取关')+'（'+inputs.length+' 人）'
}
async function reviewAction(op,b){
  if(op==='stopUnfollowReview'){
    notice(await api('action',{op}))
    return
  }
  if(op==='startReview'){
    const items=[...document.querySelectorAll('#reviewList input:checked')].map(e=>reviewList[Number(e.value)])
    if(!items.length)return
    const dailyLimit=$('#reviewLimit').valueAsNumber
    if(!$('#reviewLimit').validity.valid||!Number.isInteger(dailyLimit)){ $('#reviewLimit').closest('details').open=true; return $('#reviewError').textContent='请填写有效的每日上限' }
    b.disabled=true
    try{
      dismissedReview=false
      await api('action',{op:'reviewUnfollow',keys:items.map(x=>x.key),action:reviewActionType,ticket:reviewTicket,automatic:true,acceptedRisk:true,background:$('#reviewBackground').checked,dailyLimit,confirmed:true})
      notice('')
      $('dialog').close()
      if(reviewSingle)selected.delete(items[0].key)
      else selected.clear()
      await render()
    }catch(error){$('#reviewError').textContent=error.message}
    finally{b.disabled=false}
    return
  }
  if(op==='excludeMutual'){
    document.querySelectorAll('#reviewList input[data-mutual="1"]').forEach(el=>el.checked=false)
    return reviewCount()
  }
  const single=op==='removeFollower'||op==='unfollow'
  if(!single&&!selected.size)return notice('请先勾选账号，可以跨页选择。')
  const action=op==='removeFollower'||op==='previewRemoval'?'removeFollower':'unfollow'
  const result=await api('action',{op:'previewUnfollow',action,keys:single?[editing.k]:[...selected]})
  reviewSingle=single
  const removal=action==='removeFollower'
  reviewList=result.rows
  reviewTicket=result.ticket
  reviewActionType=result.action
  $('#detail').innerHTML='<h2>'+relationTitle(reviewActionType)+' · '+(single?'仅此账号':'勾选名单')+'</h2>'+
    '<p>本地匹配 '+reviewList.length+' 人，互关 '+reviewList.filter(r=>r.mutual).length+' 人。排除 '+result.skipped+' 个关系不匹配、缺少数字 ID 或无法核验的账号。</p>'+
    '<p><strong>'+(reviewActionType==='removeFollower'?'将对方从你的关注者中移除，保留你对对方的关注，不屏蔽。':'取消你对对方的关注，不移除粉丝。')+'</strong> 取消勾选要保留的账号。只核对对方主页。名单有效期 10 分钟。</p>'+
    '<p>确认一次后，专用 Chrome 将按下方勾选顺序自动'+(removal?'移除关注者':'取消关注')+'。缺少用户名的账号会跳过。</p>'+
    '<label><input id=reviewBackground type=checkbox checked> 最小化专用 Chrome，在后台处理</label>（需登录或验证时请取消勾选）'+
    '<details><summary>每日上限与执行记录</summary><label>本地每日上限 <input id=reviewLimit required type=number min=0 max=999999 step=1 value=0></label>'+
    '<p>今天已核实 '+result.today+' 次此类变更。0 表示不另设上限，按本机自然日分别统计本工具已核实的变更。未完成的账号不自动续跑。</p></details>'+
    (reviewList.some(r=>r.mutual)?btn('excludeMutual','排除全部互关'):'')+' <strong id=reviewCount></strong>'+
    '<div id=reviewList class=progressScroll><table class=progressTable><thead><tr><th>复核</th><th>账号</th><th>昵称</th><th>数字 ID</th><th>分组</th><th>互关</th></tr></thead><tbody>'+
    reviewList.map((r,i)=>'<tr><td><input type=checkbox checked value="'+i+'" data-mutual="'+r.mutual+'" aria-label="复核 '+esc(r.handle||r.number)+'"></td><td>'+esc(r.handle?'@'+r.handle:'待核对')+'</td><td>'+esc(r.name)+'</td><td>'+esc(r.number)+'</td><td>'+esc(r.label)+'</td><td>'+(r.mutual?'互关':'未记录')+'</td></tr>').join('')+
    '</tbody></table></div><p id=reviewError role=alert></p>'+
    '<p>X 禁止网页脚本自动操作，可能永久停用账号。已执行的操作无法自动撤销。遇到验证、限流或结果不明时停止。</p>'+btn('startReview','开始处理')
  document.querySelectorAll('#reviewList input').forEach((input,i)=>{
    if(!reviewList[i].handle){input.checked=false;input.disabled=true}
  })
  $('#reviewList').onchange=reviewCount
  reviewCount()
  if(!$('dialog').open)$('dialog').showModal()
  $('dialog').scrollTop=0
}
