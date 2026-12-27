let preview, paidTimer, paidRunning=false, paidSending=false
const apiModes={
  bridges:'优先补中间评论 · 已有回复我的线索',
  incoming:'别人回复我 · 按回复日期搜索',
  gaps:'合并补缺 · 点赞数和本人评论关系',
  missing:'只补缺失的点赞数',
  relations:'补本人评论缺失的直接上级或回复对象',

  new:'我的帖子和回复（默认存档之后）',
  refresh:'刷新本人帖子的互动数（默认近 30 天）',
  parents:'较贵 · 补查我回复过的所有缺失上级',
  authors:'我给谁点赞 · 补我点赞帖子的作者 ID',
  likers:'谁赞了我的帖子（可指定单帖）'
}
function modeHelp(){
  const m=$('#xMode').value
  $('#xPostBox').hidden=m!=='likers'
  $('#xDateHint').textContent=({authors:'按被赞帖子的发布日期筛选。缺发帖时间时用帖子 ID 估算日期，无法判断时跳过。',likers:'按本人帖子的发布日期筛选，指定单帖也受日期限制。',parents:'按我回复的日期选取上级。',bridges:'按我回复的日期选取上级。',incoming:'按对方的回复日期搜索。',new:'填写开始日期可查询存档之前的帖子，已有帖子也可能收费。'})[m]||'按本人帖子或回复的发布日期筛选。固定日期优先于默认范围。'
  $('#xLimit').max=m==='likers'?7500:50000
  $('#xLimit').value=m==='likers'?10:100
  $('#xHelp').textContent=m==='authors'?
    '只查我的点赞记录中作者未知的帖子，按帖子 ID 从新到旧，每次最多 100 条。仅补作者 ID 和发帖时间，不查询用户资料，不推算点赞时间。查不到的帖子 7 天内跳过。参考 $0.005 / 返回帖，建议先试 100 条。':
    m==='likers'?
    '仅查本人帖子，输入 ID 可只查一帖，留空按缺口逐帖查。网页已补齐或 API 已读完的名单会跳过。赞数增长后可能再次返回已知用户，按实际返回情况计费。上限按返回的用户条数计算，每批最多 75 页、每页最多 100 条。确认有剩余额度时连续逐页请求，缺少额度信息时页间等待 12.1 秒，限流即停。75 页指请求页数，与返回人次和账单分开计算。liking_users 返回用户列表，按用户读取 $0.010/人估算。预览假设读满且账号均不同，运行时按本批不同用户 ID 估算。同一 UTC 日已计费的账号通常会去重，跨日重新计算。需有 like.read、tweet.read、users.read 权限的用户访问令牌。':
    ({bridges:'定向查 A 的帖子 ID，优先处理已有回复本人线索但缺直接上级的评论。结果见「回复分析 → 双向对话」。无须付费也可先用「采集任务 → 补中间评论」。',
      parents:'包括你主动评论的他人主帖，未必是回复你。先用优先补中间评论或历史搜索。',
      incoming:'按对你的直接回复搜索，含你没有回应的评论。与按 ID 补采可能重叠，建议按需求选择。'}[m]||'')+
      ' 普通帖子按 $0.005 / 条估算。搜索最低 10 条，历史从最新页开始，按页续采。搜索返回本地已有的帖子也可能收费。'
  resetPaid()
}
function pendingText(r){
  const next=r.unfinished_posts||0, recheck=r.recheck_posts||0
  return '未查 '+(r.pending_posts-next-recheck)+' 帖，待续页 '+next+' 帖，赞数增加待复查 '+recheck+' 帖'
}
function costText(r,actual=false){
  if(r.mode!=='likers')return '按帖子读取测算 $'+r.usd.toFixed(3)
  return '按用户读取 $0.010/人'+(actual?'（本批去重 '+(r.distinct||0)+' 人）':'（假设读满且账号均不同）')+'估算 $'+(r.user_usd??r.usd).toFixed(3)+'，实际扣费以 X 控制台为准'
}
function paidPanel(){
  return panel('<h2>1　先导入 X 存档</h2>选择解压后的存档目录，需含 account.js 和 tweets.js。已导入可跳过。'+btn('nav','数据导入','imports')+
    '<p>存档已有的点赞数（包括 0）保留。想获取最新数值，可选择刷新近 30 天。点赞人名单单独计费，不会随其他任务启动。</p>')+
    panel('<h2>2　免费估算</h2>'+modeControl('x','bridges')+' <span id=xPostBox hidden>帖子 ID <input id=xPost inputmode=numeric placeholder="留空自动选帖"> <label><input id=xPriority type=checkbox>自动选帖时优先查点赞缺口大的帖子</label> '+skipControl('xSkip')+'</span> <label>本次最多读取 <input id=xLimit type=number min=1 max=50000 value=200> 条</label>'+btn('xPlan','检查本地缺口')+
    collectionDates('x')+'<p id=xDateHint></p><p id=xHelp></p>'+
    '<p id=xPreview role=status></p>')+
    panel('<h2>3　确认后付费读取</h2><input id=xToken autocomplete=off type=password placeholder="Bearer Token">'+
    '<button data-op=xRun disabled>确认并开始</button>'+btn('xStop','本页后停止')+
    '<p id=xHint role=status></p>'+
    '<p>令牌仅用于本次请求，不存入数据库。仅限手动启动。请在 <a href="https://console.x.com/" target=_blank rel=noreferrer>X 开发者控制台</a>核实价格及设置消费限额。关闭页面不会中止已启动的任务。</p><p id=xProgress role=status></p>')
}
function resetPaid(){
  preview=null
  $('#xPreview').textContent=''
  paidControls()
}
function paidControls(){
  const run=$('[data-op=xRun]')
  if(!run)return
  const busy=paidRunning||paidSending
  const token=$('#xToken').value.trim()
  const empty=preview?.cap===0
  run.disabled=busy||empty||(!preview&&!token)
  run.textContent=paidSending?'处理中…':paidRunning?'正在采集':!preview&&token?'重新估算并确认':'确认并开始'
  $('[data-op=xPlan]').disabled=busy
  $('#xHint').textContent=busy?'请等待本次操作结束。':empty?'没有待采集记录，可更换模式或重新检查。':
    !preview?'输入令牌后可以重新估算。只有再次确认费用才会请求 X。':'请核对上方预估费用，确认后再开始。'
}
function httpHint(code){
  const hint={
    401:'认证失败。请使用有效的 Bearer Token，不要填 API Key 或 Secret。更换令牌后可重新估算并确认。',
    402:'请在 X 开发者控制台核对额度和余额。',
    403:'当前凭据没有访问权限，请检查接口权限和令牌类型。',
    429:'已触发限流或用量上限，请稍后再试。'
  }
  return '上次请求返回 HTTP '+code+'。'+(hint[code]||'请核对接口参数和服务状态。')
}
async function paidProgress(){
  const target=$('#xProgress')
  if(!target)return
  const r=await api('x/status')
  if(target!==$('#xProgress'))return
  const state={idle:'尚未运行',running:'读取中',finished:'本批结束',limit:'已到上限或剩余额度不足一页，重新估算可继续',rate:'达到限流阈值，已停止',partial:'部分结果不可用，请核对后继续',invalid:'返回格式异常，已停止',error:'网络或写入异常，已停止。请先核对账单',stopped:'已停止'}
  if(r.mode==='likers')state.limit=r.read>=r.cap?'已达本批返回人次上限':'已达本批 75 页上限'
  const wasRunning=paidRunning
  paidRunning=r.state==='running'
  if(wasRunning&&!paidRunning)showProgress(true)
  paidControls()
  target.textContent=(r.state==='http'?httpHint(r.code):state[r.state]||r.state)+(r.mode?' · '+apiModes[r.mode]+' · 返回 '+r.read+' / '+r.cap+' 条，写入或更新 '+r.saved+' 条，其中新增 '+r.added+' 条 · '+costText(r,true):'')
  if(r.mode==='likers'){
    if(r.initial_posts!=null){
      const scope=(r.single_post?'指定单帖':'自动选帖')+' · '+(r.start||'不限起日')+' 至 '+(r.end||'不限止日')
      target.textContent+=' · '+scope+' · 本批读完 '+r.completed_posts+' 帖，待查 '+r.initial_posts+' → '+(r.recount_failed?'约 ':'')+r.pending_posts+' 帖（'+pendingText(r)+'）'
    }
    if(r.deferred_posts)target.textContent+=' · 暂缓 '+r.deferred_posts+' 帖'
    target.textContent+=' · 成功读取 '+(r.pages||0)+' / 75 页'
    if(r.remaining!=null)target.textContent+=' · 上次响应剩余 '+r.remaining+' 次'
    if(r.reset)target.textContent+=' · 额度重置 '+new Date(r.reset*1000).toLocaleTimeString()
    if(paidRunning && r.delay!=null)target.textContent+=' · 页间等待 '+r.delay+' 秒'
  }
  clearTimeout(paidTimer)
  if(r.state==='running')paidTimer=setTimeout(()=>paidProgress().catch(fail),1500)
}
function setupPaid(){
  clearTimeout(paidTimer)
  paidRunning=paidSending=false
  $('#xToken').oninput=paidControls
  resetPaid()
  $('#xMode').onchange=modeHelp
  $('#xStart').oninput=$('#xEnd').oninput=resetPaid
  $('#xSkip').onchange=$('#xPriority').onchange=resetPaid
  $('#xLimit').oninput=$('#xPost').oninput=resetPaid
  modeHelp()
  paidProgress().catch(fail)
}
async function paidAction(op){
  if(op==='xStop'){notice(await api('x/stop',{}));return paidProgress()}
  if(paidRunning||paidSending)return
  const field=$('#xToken')
  paidSending=true
  paidControls()
  try{
    if(op==='xPlan'||!preview||Date.now()>=preview.expires){
      resetPaid()
      const mode=$('#xMode').value,limit=Number($('#xLimit').value)
      if(!Number.isInteger(limit)||limit<1||limit>Number($('#xLimit').max))return notice('读取上限请填写 1～'+$('#xLimit').max+' 的整数')
      const post=mode==='likers'?$('#xPost').value.trim():''
      const skip=mode==='likers'&&!post?$('#xSkip').value:'off'
      const priority=mode==='likers'&&!post&&!$('#xPriority').disabled&&$('#xPriority').checked
      const {start,end}=readCollectionDates('x')
      const range=start||end?(start||'默认起点')+' 至 '+(end||'最新')+'（UTC，含首尾）':'默认日期范围'
      const expires=Date.now()+295000
      const result=await api('x/plan',{mode,limit,post,priority,start,end,skip})
      if(field!==$('#xToken')||(mode==='likers'&&post!==$('#xPost').value.trim())||mode!==$('#xMode').value||limit!==Number($('#xLimit').value))return
      if(mode==='likers'&&!post&&priority!==$('#xPriority').checked)return
      if(start!==$('#xStart').value||end!==$('#xEnd').value)return
      if(mode==='likers'&&!post&&skip!==$('#xSkip').value)return
      preview={...result,post,expires,priority,range}
      $('#xPreview').textContent=range+' · '+(mode==='likers'?'待查 '+result.eligible+' 帖'+(result.pending_posts!=null?'（'+pendingText(result)+'）':'')+'。本次暂缓 '+(result.deferred_posts||0)+' 帖。待查帖记录赞数合计 '+result.estimate+'。每帖名单读到最后一页才移出待查。存档总数 '+result.archive+' 帖，不随补采减少。':result.eligible==null?
        (result.resume?'继续未完成的分页':'搜索范围')+' '+result.start+' 至 '+result.end+'（不含该结束时刻）。实际数量未知。':
        '可查询 '+result.eligible+' 条，全部返回约 $'+(result.eligible*.005).toFixed(3)+'。')+'本批最多 '+result.cap+(mode==='likers'?' 人次。':' 条，')+costText(result)+'。'
      notice(result.cap?'预览有效期 5 分钟，尚未请求 X。':'无需请求 X。')
      if(op==='xPlan'||!result.cap)return
    }
    if(!preview?.cap)return
    const token=field.value.trim().replace(/^Bearer\s+/i,'')
    if(!/^[!-~]{10,4096}$/.test(token))return notice('请填写完整 Bearer Token，检查是否含空格或换行。')
    const selection=preview.mode!=='likers'?'':preview.post?' · 帖子 '+preview.post:preview.priority?' · 大缺口优先':' · 自动选帖'
    if(!confirm(apiModes[preview.mode]+selection+' · '+preview.range+'，最多 '+preview.cap+' 条，'+costText(preview)+'。是否发起真实付费请求？'))return
    const ticket=preview.ticket
    field.value=''
    resetPaid()
    await api('x/run',{ticket,token,confirmed:true})
    if(field!==$('#xToken'))return
    notice('已提交。请查看任务进度。')
    await paidProgress()
  }finally{
    if(field===$('#xToken')){
      paidSending=false
      paidControls()
    }
  }
}
