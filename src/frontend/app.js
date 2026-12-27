const $ = s => document.querySelector(s),
  esc = x => String(x ?? '—').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';')
const pages = {
  overview: '数据总览',
  monthly: '月度互动变化',
  mutual: '双向关系',
  network: '社交关系图',
  posts:'帖子管理',
  likedPosts:'点赞分析',
  incoming:'回复分析',
  fans: '关注关系管理',
  tasks: '采集任务',
  paid: 'X API 补采',
  imports: '数据导入',
  backup: '数据备份',
  debug: 'Debug 中心',
  settings: '系统设置',
  events: '互动证据'
}
const sections = {
  数据分析:['overview','monthly','mutual','network'],
  内容与互动:['posts','likedPosts','incoming'],
  关系管理:['fans'],
  数据采集:['tasks','paid','imports'],
  系统与高级:['events','backup','debug','settings']
}
// Keys stay aligned with the API so each tab retains its query and export.
const tabs = {
  posts:{posts:'全部帖子与上下文',main:'我的主帖',comments:'我的评论',others:'其他人的帖子'},
  likedPosts:{likedPosts:'按帖看点赞人',receivedLikes:'别人赞我',givenLikes:'我赞别人'},
  incoming:{incoming:'别人回复我',outgoing:'我回复别人',chains:'双向对话'},
  events:{events:'全部互动',likes:'点赞互动'}
}
function pageFor(key){
  return Object.keys(tabs).find(page=>Object.hasOwn(tabs[page],key))||key
}
function showNavigation(){
  const page=pageFor(view)
  $('h1').textContent=pages[page]
  for(const button of document.querySelectorAll('nav button')){
    const active=button.dataset.val===page
    button.classList.toggle('active',active)
    if(active)button.setAttribute('aria-current','page')
    else button.removeAttribute('aria-current')
  }
  const bar=$('#viewTabs')
  bar.hidden=!tabs[page]
  if(bar.dataset.page!==page){
    bar.dataset.page=page
    bar.innerHTML=Object.entries(tabs[page]||{}).map(([key,title])=>btn('tab',title,key)).join('')
  }
  for(const button of bar.querySelectorAll('button')){
    button.setAttribute('aria-pressed',String(button.dataset.val===view))
  }
}
const labels = {
  path:'对话路径',starter:'发起方',pending:'最后未见回复',rounds:'完整轮数',replyCount:'连续回复数',startedAt:'首次回复',lastAt:'最后回复',lastPost:'最后一条',gap:'末帖回复缺口',
  reason:'推测依据',
  firstPost:'我的原帖或评论',myReply:'我的再回复',sentAt:'我回复的时间',recent:'近 7 天观察到的变化（UTC）',targetEvidence:'回复方向证据',
  likeList:'点赞用户名单',
  priorDirection:'上月方向',priorSent:'上月我回复',priorReceived:'上月回复我',
  month:'月份',previous:'上月',prior:'上月次数',delta:'环比增减',change:'变化',direction:'本月方向',earned:'收到赞',
  k: '账号',
  id: '数字 ID',
  name: '昵称',
  note: '本地备注',
  score: '评分',
  total: '互动',
  outScore:'我主动得分',inScore:'对方主动得分',outTotal:'我主动次数',inTotal:'对方主动次数',receivedLikes:'收到的赞',
  sent: '我回复',
  received: '回复我',
  onRoot: '回复我主帖',
  onComment: '回复我评论',
  direct: '我主动评论',
  main: '主帖赞',
  comments: '评论赞',
  inside: '回评赞',
  outside: '外评赞',
  partial: '归属待定赞',
  unknown: '未分类赞',
  given: '我点赞',
  days: '天数',
  streak: '连续天',
  last: '最近互动',
  balance: '双向比例',
  initiative: '主动比例',
  threads: '对话数',
  group: '分组',
  label: '分类',
  fan: '粉丝',
  following: '关注',
  i: '帖子 ID',
  parent: '上级',
  root: '根帖',
  quote: '引用',
  owner: '根作者',
  u: '作者',
  created: '帖子发表',
  status: '确认状态',
  depth: '深度',
  source: '来源',
  type: '类型',
  knownLikes: '已知点赞者',
  knownReplies: '已知回复',
  likes: '页面赞数',
  replies: '页面回复数',
  reposts: '转帖数',
  at: '互动发生时间', observed:'点赞首次入库',
  action: '行为',
  target: '回复对象 A',
  n: '给 A 的评论赞',
  unique: '独立评论',
  ratio: '主帖赞比例',
  coverage: '证据覆盖率',
  concentration: '集中度',
  halfLife: '半衰期（天）',
  mutual: '双向奖励',
  onUnknown: '回复我未分类帖'
}
const fields = {
  receivedLikes:'k name id i at observed created source status',
  givenLikes:'i k name id at observed created source status',
  chains:'firstPost k name i at myReply sentAt status',
  conversations:'k name starter rounds replyCount pending startedAt lastAt firstPost lastPost gap',
  incoming:'k action i at parent root status source',
  outgoing:'k action i at parent root status source',
  monthly:'k name month total prior delta change priorDirection direction sent received given earned days priorSent priorReceived',
  overview: 'k name note id fan following group score label total sent received direct onRoot onComment main comments inside outside partial unknown given days streak last balance initiative threads',
  rank: 'k name id score label total sent received direct onRoot onComment main comments inside outside partial unknown given days streak last balance initiative threads group',
  posts: 'i u type status created parent target root owner depth quote knownLikes knownReplies likes replies reposts source',
  events: 'k action i at observed created parent target root owner status source',
  fans: 'k name id fan following group total last label'
}
let view = 'overview',
  cfg, statusData = {},
  offset = 0,
  sort = '',
  desc = true,
  serial = 0,
  current = {},
  selected = new Set()
const fmt = x => '<pre>' + esc(JSON.stringify(x, null, 2)) + '</pre>'
const btn = (a, t, v = '') => '<button data-op="' + a + '" data-val="' + esc(v) + '">' + esc(t) + '</button>'
const options = arr => arr.map(x => '<option>' + esc(x) + '</option>').join('')
const panel = x => '<div class=panel>' + x + '</div>'
const notice = x => $('#notice').textContent = x
async function api(url, body) {
  const res = await fetch('/api/' + url, body ? {
    method: 'POST',
    headers: {
      'X-Local': '1',
      'Content-Type': 'application/json'
    },
    body: JSON.stringify(body)
  } : {})
  if (!res.ok) throw Error((await res.json().catch(() => ({}))).detail || res.status)
  return res.json()
}

function params() {
  const p = new URLSearchParams({
    view: view === 'overview' ? 'rank' : view,
    offset,
    sort,
    desc,
    limit: view === 'network' ? networkCount : 40
  })
  for (const k of 'q start end fan group'.split(' ')) {
    const el = $('#' + k)
    p.set(k, el.type === 'checkbox' ? el.checked : el.value)
  }
  if(view==='network')p.set('direction',networkDirection)
  if(view==='chains' && $('#chainMode').value==='conversations'){
    p.set('view','conversations')
    for(const k of ['starter','pending','min_rounds'])p.set(k,$('#'+k).value)
  }
  if(accountView()){
    p.delete('group')
    p.delete('fan')
    p.set('account_filters',JSON.stringify(choices))
    if(view==='fans' && !(relation in presets))p.set('relation',relation)
  }
  return p
}

function person(k) {
  if (!k) return '—'
  const u = current.users?.[k] || {},
    name = u.handle ? '@' + u.handle : k
  const face = u.cached ? '<img loading=lazy src="/api/avatar?k=' + encodeURIComponent(k) + '">' : '<span class=face>' + esc(name.replace('@', '')[0]) + '</span>'
  return face + '<a target=_blank rel=noreferrer href="https://x.com/' + (u.handle ? encodeURIComponent(u.handle) : 'i/user/' + encodeURIComponent(k)) + '">' + esc(name) + '</a>'
}
const link = i => i ? '<a target=_blank rel=noreferrer href="https://x.com/i/status/' + encodeURIComponent(i) + '">' + esc(i) + '</a>' : '—'

function col(k, v, n) {
  if(k==='starter')return ({me:'我主动',other:'对方主动',unknown:'待核实'})[v]
  if(k==='pending')return v==='me'?'未见我接着回':'未见对方接着回'
  if(k==='gap')return v?'待补查':'—'
  if(k==='lastPost')return link(v)
  if (['k', 'u', 'target', 'owner'].includes(k)) return person(v)
  if (['i', 'parent', 'root', 'quote','firstPost','myReply'].includes(k)) return link(v)
  if (k === 'action') return esc(labels[v] || v)
  if (view==='fans' && ['fan','following'].includes(k))return '<span class="relationMark" data-active="'+(v==null?'unknown':v?'yes':'no')+'">'+(v==null?'未知':v?'是':'否')+'</span>'
  if (['fan', 'following'].includes(k)) return v == null ? '未知' : v ? '是' : '否'
  if(k==='note')return v?'<span class=accountNote title="'+esc(v)+'">'+esc(v.split('\n')[0])+'</span>':'—'
  if(k==='name'&&!v)return '待补全'
  if(k==='source' && v==='my-like')return '网页确认点赞'
  if(k==='observed'&&!v)return '—'
  if(k==='at'&&!v)return '未提供'
  if (v == null) return '未知'
  return typeof v === 'number' && n >= 0 ? btn('detail', v, n) : esc(v)
}

function table(rows, keys, evidence = false) {
  const controls = (r,n) => {
    if (evidence) return ''
    const check = r.k && view==='fans'
      ? '<input type=checkbox title="Shift 连选 · Ctrl 单独切换" data-key="'+esc(r.k)+'" '+(selected.has(r.k)?'checked':'')+'>':''
    const list = ['main','comments','posts'].includes(view) && r.u===current.me && /^\d+$/.test(r.i)
      ? ' <a href="https://x.com/XLOCAL_OWNER/status/'+r.i+'/likes" target="_blank" rel="noreferrer">查看点赞名单 ↗</a>':''
    return check+btn('detail','明细',n)+list+(accountView()?btn('edit',view==='fans'?'管理':'备注',n):'')
  }
  const headers = keys.map(k => '<th data-op=sort data-val="' + k + '">' + esc(view==='chains'&&k==='firstPost'&&current.starts?'起始帖':view==='chains'&&k==='i'?'对方的回复':k==='at' && ['givenLikes','receivedLikes','likes'].includes(view)?'点赞时间':labels[k] || k) + (sort === k ? (desc ? ' ↓' : ' ↑') : '') + (!evidence && accountView() && k in facetNames ? facetButton(k,true):'') + '</th>').join('')
  return '<div class="panel scroll"><table><thead><tr><th>操作</th>' + headers + '</tr></thead><tbody>' + rows.map((r,n)=>'<tr><td>'+controls(r,n)+'</td>'+ keys.map(k => '<td>' + col(k, r[k], evidence ? -1 : n) + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>'
}

function manualFavorites(){
  const m=statusData.manualFavorites
  return (statusData.current_task==='running'?'':'<p>采集已暂停。'+btn('task','恢复自动采集','running')+'</p>')+'<p>在已登录本人的浏览器中打开 <a href="https://x.com/i/history/likes" target="_blank" rel="noreferrer">我的喜欢 ↗</a>，下滑即可补录已确认的点赞。'+
    (m?'本次看板启动后已读取 '+m.scanned+' 条（含重复），补齐 '+m.matched+' 条作者，新增 '+(m.added||0)+' 条点赞。':'等待页面记录。')+'</p>'
}
function groupedLikes(d){
  const summary=panel('共 '+d.total+' 条帖子或评论 · '+d.records+' 条点赞记录 · '+d.people+' 个账号'+
    '<p>默认按发帖时间（UTC）排序，含尚无名单的新帖。人数随账号筛选变化，缺口按全部已记录账号计算。页面赞数来自采集时的快照，可能含自赞或已取消的赞。冲突待核表示帖子关系存在矛盾。</p>'+
    btn('sort','按发表时间','created')+btn('sort','按已记录人数','knownLikes')+btn('sort','按页面赞数','likes'))
  return summary+d.rows.map(r=>'<article class="panel likedPost"><strong>'+esc(r.type)+' · '+esc((r.created||'日期未知').replace('T',' ').slice(0,19)+(r.created?.includes('T')?' UTC':'')+(r.inferredTime?'（按帖子 ID）':''))+'</strong>　'+link(r.i)+
    '　<a target="_blank" rel="noreferrer" href="https://x.com/XLOCAL_OWNER/status/'+encodeURIComponent(r.i)+'/likes">在 X 查看名单 ↗</a>'+
    '<p>已记录 '+r.knownLikes+' 人 · 页面赞数 '+esc(r.likes??'未知')+' · '+(r.type==='冲突待核'||r.type==='转帖'?'不自动补采':r.listComplete&&(r.likes==null||r.captured<r.likes)?'已读完可见名单':r.likes==null?'等待页面更新':r.likes===0?'页面暂无赞':r.captured>=r.likes?'已达到页面赞数':'名单缺 '+(r.likes-r.captured)+' 人')+'</p><div class="likers">'+
    r.members.map(k=>'<div>'+person(k)+' '+esc(d.users[k].name||'')+'</div>').join('')+'</div></article>').join('')
}

const savedCount=Number(localStorage.networkCount)
let networkCount=Number.isInteger(savedCount)&&savedCount>=1&&savedCount<=100?savedCount:32
function networkLayout(rows,metric,peak) {
  // Use dense ranks for local contrast and log gaps to keep outliers close.
  const placed=[], levels=new Set(rows.map(row=>row[metric])).size
  const logValue=row=>Math.log1p(Math.max(0,row[metric]))
  const high=logValue(rows[0]), spread=high-logValue(rows.at(-1))
  const span=42*(Math.sqrt(levels)-1)+Math.min(45,(levels-1)*12)
  let distance=142, rank=0
  return rows.map((row,n)=>{
    const value=Math.sqrt(Math.max(0,row[metric]))
    const weight=value/Math.sqrt(peak||1), r=Math.max(14,50*weight)
    const lower=n>0&&row[metric]<rows[n-1][metric]
    if(lower)rank++
    const fraction=rank/Math.max(1,levels-1)
    const logGap=(high-logValue(row))/(spread||1)
    const preferred=142+span*(0.8*fraction+0.2*logGap)
    distance=Math.max(distance+(lower?Math.min(6,span/levels):0),preferred)
    const half=Math.max(57,r+9)
    for(;;distance+=4){
      let best=null, quality=-1
      for(let j=0;j<120;j++){
        const angle=(n*2.399963+j*Math.PI/60)-Math.PI/2
        const x=distance*Math.cos(angle), y=distance*Math.sin(angle)
        if(Math.abs(x)<half+70 && y+r+46>-70 && y-r-9<95)continue
        let gap=Infinity
        for(const p of placed){
          if(Math.abs(x-p.x)<half+p.half+6 && Math.abs(y-p.y)<r+p.r+58){gap=-1;break}
          gap=Math.min(gap,1-Math.cos(angle-p.angle))
        }
        if(gap>quality){quality=gap;best={x,y,angle,r,weight,half}}
      }
      if(best){placed.push(best);return best}
    }
  })
}
const networkModes={out:'我主动互动',in:'对方主动互动',both:'双向互动'}
let networkDirection='both'
function networkEdge(x,y,r,weight,row,metric,title){
  const showOut=networkDirection!=='in',showIn=networkDirection!=='out'
  const out=metric==='score'?row.outScore:row.outTotal
  const inc=metric==='score'?row.inScore:row.inTotal
  // Compare the two ends of the same link. Single-direction views use the graph scale.
  const share=out+inc?out/(out+inc):0.5
  const start=64,end=Math.hypot(x,y)-r-7
  const arrow=(side,tip,ratio)=>{
    const size=networkDirection==='both'?4+11*ratio:5+10*weight
    const base=tip+(side==='out'?-size:size)
    return '<path class="arrow-'+side+'" d="M'+tip+' 0 L'+base+' '+(size*.53)+' V'+(-size*.53)+' Z"/>'
  }
  return '<g class="networkEdge" transform="rotate('+Math.atan2(y,x)*180/Math.PI+')"><title>'+esc(title)+'</title>'+
    '<line x1="'+start+'" x2="'+end+'" stroke="var(--muted)" stroke-opacity=".38" stroke-width="'+(0.7+3*weight)+'"/>'+
    (showOut?arrow('out',end,share):'')+(showIn?arrow('in',start,1-share):'')+'</g>'
}
function network(rows) {
  const metric=sort==='total'?'total':'score', unit=metric==='total'?'次':'分'
  const peak=current.peak ?? Math.max(0,...rows.map(r=>r[metric]))
  const controls=['score','total'].map(k=>'<button data-op="networkMetric" data-val="'+k+'" aria-pressed="'+(k===metric)+'">'+(k==='score'?'互动得分':'互动次数')+'</button>').join('')
  const modes=Object.entries(networkModes).map(([v,t])=>'<button data-op="networkDirection" data-val="'+v+'" aria-pressed="'+(networkDirection===v)+'">'+t+'</button>').join('')
  const legend=(networkDirection==='in'?'':'<b class="arrow-out">我 → 对方</b>')+
    (networkDirection==='out'?'':'<b class="arrow-in">对方 → 我</b>')+
    (networkDirection==='both'?'仅显示双方都有点赞或回复的账号。同一条线两端，箭头越大，该方向的'+(metric==='score'?'得分越高。':'次数越多。'):'按所选方向的点赞和回复排列，箭头指向接收者。')
  const header='<div class="graphTools"><div role="group" aria-label="互动方向">'+modes+'</div><div role="group" aria-label="展示指标">'+controls+'</div>'+

    '<label>每页 <input id="networkCount" type="number" min="1" max="100" step="1" required value="'+networkCount+'"> 人</label>'+btn('networkCountApply','应用')+
    (rows.length?btn('networkZoom','放大查看'):'')+'<span>共 '+current.total+' 个账号 · 范围最高 '+peak+unit+' · 本页数值越高，离我越近</span></div><div class="edgeLegend">'+legend+'</div>'
  if(!rows.length)return panel(header+'<p>当前范围没有符合条件的账号，请切换互动方向或调整日期。</p>')
  function face(key,id,r,label) {
    const photo=current.users[key]?.cached?
      '<clipPath id="crop'+id+'"><circle r="'+r+'"/></clipPath><image clip-path="url(#crop'+id+')" href="/api/avatar?k='+encodeURIComponent(key)+'" x="-'+r+'" y="-'+r+'" width="'+2*r+'" height="'+2*r+'" preserveAspectRatio="xMidYMid slice"/>':''
    return '<circle class="rim" r="'+(r+4)+'"/><circle fill="var(--bg)" r="'+r+'"/><text y="5">'+esc(label)+'</text>'+photo
  }
  const layout=networkLayout(rows,metric,peak)
  const measure=document.createElement('canvas').getContext('2d')
  measure.font='650 15px '+getComputedStyle(document.body).fontFamily
  const width=2*Math.max(300,...layout.map(p=>Math.abs(p.x)+p.half+15))
  const height=2*Math.max(210,...layout.map(p=>Math.abs(p.y)+p.r+52))
  const lines=[],nodes=[]
  rows.forEach((row,n)=>{
    const {x,y,r,weight}=layout[n]
    const name=current.users[row.k]?.note?.split('\n')[0]||row.name||'@'+(row.handle||row.k)
    const short=Array.from(name).length>10?Array.from(name).slice(0,9).join('')+'…':name
    const title=name+' · '+(row.handle?'@'+row.handle:row.k)+' · 我 → 对方 '+row.outTotal+' 次 / '+row.outScore+' 分 · 对方 → 我 '+row.inTotal+' 次 / '+row.inScore+' 分'
    lines.push(networkEdge(x,y,r,weight,row,metric,title))
    nodes.push('<g transform="translate('+x+' '+y+')" class="peer" role="button" tabindex="0" data-op="detail" data-val="'+n+'"><title>'+esc(title)+'</title>'+
      face(row.k,n,r,Array.from(name.replace(/^@/,''))[0])+'<text class="person" y="'+(r+22)+'" '+(measure.measureText(short).width>104?'textLength="104" lengthAdjust="spacingAndGlyphs"':'')+'>'+esc(short)+'</text><text class="amount" y="'+(r+40)+'">'+row[metric]+unit+'</text></g>')
  })
  return panel(header+'<div class="scroll"><svg class="network" viewBox="'+[-width/2,-height/2,width,height].join(' ')+'"  text-anchor="middle" aria-label="以我为中心的互动关系">'+
    lines.join('')+nodes.join('')+
    '<g class="close"><circle r="65" fill="var(--brand)" opacity=".11"/>'+face(current.me,'Me',55,'我')+'<text class="person" y="83">我</text></g></svg></div>'+
    '<small>悬停查看双方次数与得分。距离主要看本页排名。头像面积跨页同尺度，小头像设有显示下限 · 点击头像查看明细 · 未知点赞时间按帖子日期筛选（UTC）</small>'+
    '<details class="graphHelp"><summary>互动得分怎么算？</summary>两个方向分别计算，双向得分为两者之和。双方共用主帖回复、评论回复、主帖赞和评论赞的权重，未确认主帖的互动按评论档计算。沿用时间衰减、同日递减、互动天数、连续天数与对话加分。图谱不另加互评奖励，分数与总览可能不同。主动表示发出点赞或回复，不代表发起整段对话。</details>')
}
const presets={followers:{fan:['是']},following:{following:['是']},mutual:{fan:['是'],following:['是']}}
const facetNames={group:'分组',label:'自动分类',fan:'是我的粉丝',following:'我已关注'}
const accountView=()=>view==='overview'||view==='fans'
let relation='all',editing,choices={}
function setScope(scope){
  relation=scope
  delete choices.fan
  delete choices.following
  Object.assign(choices,presets[scope])
}
function facetButton(key,compact=false){
  const values=choices[key]
  const title=facetNames[key]+(values?' · '+values.join('、'):'')
  return '<button data-op="facet" data-val="'+key+'" title="'+esc(title)+'" aria-label="'+esc(title)+'" aria-pressed="'+!!values+'">'+
    (compact?'':esc(facetNames[key]+(values?' · '+(values.length===1?values[0]:values.length+' 项'):'')))+' ▾</button>'
}
function accountBar(){
  return '<div class="accountBar">'+Object.keys(facetNames).map(k=>facetButton(k)).join('')+
    btn('resetFacets','清除筛选')+'<span>符合条件 '+current.total+' 人</span></div>'
}
function openFacet(anchor,key){
  const menu=$('#facetMenu')
  const counts=current.facets[key]
  const base=key==='group'?cfg.groups:key==='label'?[]:['是','否','未知']
  const values=[...new Set([...base,...Object.keys(counts),...(choices[key]||[])])]
  menu.innerHTML='<strong>'+facetNames[key]+'</strong><input type="search" placeholder="搜索选项" aria-label="搜索选项">'+
    '<label><input type="checkbox" class="checkAll">全选</label><div class="facetList"></div>'+
    (view==='fans'?btn('resetFacets','清除全部筛选'):'')+
    '<footer>'+btn('clearFacet','清除此列')+btn('cancelFacet','取消')+btn('applyFacet','确定')+'</footer>'
  menu.dataset.field=key
  menu.querySelector('.facetList').innerHTML=values.map(v=>
    '<label><input type="checkbox" value="'+esc(v)+'" '+(!choices[key]||choices[key].includes(v)?'checked':'')+'>'+esc(v)+'<small>'+ (Object.hasOwn(counts,v)?counts[v]:0)+'</small></label>').join('')
  const search=menu.querySelector('[type=search]'),all=menu.querySelector('.checkAll')
  const inputs=[...menu.querySelectorAll('.facetList input')]
  const visible=()=>inputs.filter(x=>!x.parentElement.hidden)
  function sync(){
    const items=visible(), n=items.filter(x=>x.checked).length
    all.checked=!!n && n===items.length
    all.indeterminate=n>0 && n<items.length
    menu.querySelector('[data-op=applyFacet]').disabled=!n
  }
  search.oninput=()=>{
    inputs.forEach(x=>x.parentElement.hidden=!x.value.toLowerCase().includes(search.value.trim().toLowerCase()))
    sync()
  }
  all.onchange=()=>visible().forEach(x=>x.checked=all.checked)
  menu.onchange=sync
  sync()
  menu.showPopover()
  const rect=anchor.getBoundingClientRect()
  menu.style.left=Math.max(4,Math.min(rect.left,innerWidth-menu.offsetWidth-8))+'px'
  menu.style.top=Math.max(4,Math.min(rect.bottom+4,innerHeight-menu.offsetHeight-8))+'px'
  search.focus()
}
const states={
  profile_obscured:'主页按钮被遮挡，未执行操作',
  profile_route:'没有进入目标资料页，请检查资料链接或登录跳转',
  profile_loading:'资料页加载超时，请检查专用 Chrome',
  profile_login:'请先在专用 Chrome 登录或完成验证',
  profile_owner:'未核实当前登录的是本人账号',
  not_follower:'主页显示对方未关注你，已跳过',
  not_following:'主页显示你未关注对方，已跳过',
  profile_name:'未从资料页头部识别出目标用户名',
  profile_id:'未能从资料页头部核对数字 ID，请同步名单或手动核对',
  profile_changed:'跳转后的用户名与本地记录不同，请重新同步名单',
  profile_conflict:'资料页数字 ID 与名单不一致，已停止',
  profile_button:'未找到唯一的资料页操作按钮，请核对关注状态和页面布局',
  remove_menu:'菜单中未找到唯一的移除关注者选项，请核对对方是否仍关注你',
  confirm_missing:'未找到唯一的 X 确认弹窗，请在 X 上核实',
  restricted:'访问受限，已中断',mismatch:'确认框或目标不匹配，已中断',applying:'正在执行已确认的操作',scrolling:'正在下滑',queued:'已排队',opening:'正在专用 Chrome 核对账号',manual:'未能验证，请在 X 上手动核对。未修改本地关系。',waiting:'请在 X 弹窗核对账号并确认或取消',confirmed:'已核实变更并更新本地关系',cancelled:'已取消或页面关闭',timeout:'等待超时，请核对 X 页面',unavailable:'无法打开资料页，请检查专用 Chrome',rechecking:'已提交，正在重新核对主页关系',unverified:'未能核实结果，请先检查目标主页，勿重复提交'}
function rosterStatus(){
  const r=statusData.roster||{}, daily=statusData.rosterDaily
  const titles={scrolling:'正在下滑',queued:'已排队',checking:'核对主页总数',followers:'正在读取粉丝',following:'正在读取关注',finished:'名单已同步',partial:'部分同步，保留未核实的关系',AUTH_REQUIRED:'请在专用 Chrome 登录或完成验证',PAGE_UNAVAILABLE:'页面不可用',NETWORK_ERROR:'同步中断，请检查网络和专用 Chrome',paused:'同步已暂停',stopped:'同步已停止',SERVER_HTTP_429:'X 限流，已暂停',LOCAL_COOLDOWN:'冷却中'}
  const active=['queued','checking','followers','following'].includes(r.state)
  const when=ts=>esc(new Date(ts).toLocaleString())
  const progress=(key,name)=>name+' '+(r[key]||0)+' / '+(r.expected?.[key]??'待核实')
  const delta=(key,name)=>name+'新增 '+(r[key+'New']||0)+'，减少 '+(r[key+'Full']?r[key+'Left']:'待核实')
  const toggle=active?btn('pauseRoster','暂停名单同步'):statusData.current_task==='running'?btn('roster','立即同步'):btn('task','恢复采集','running')
  const brief=(active||r.state==='paused')?progress('followers','粉丝')+'　'+progress('following','关注'):r.at?when(r.at):''
  return '<div class="fanLine syncBrief"><strong>'+esc(titles[r.state]||'尚未同步')+'</strong><span>'+brief+'</span><div class="push">'+toggle+btn('fanToggle',fanOpen.sync?'收起详情 ▴':'同步与导入 ▾','sync')+'</div></div>'+
    '<div class="fanExtra" id="syncExtra" '+(fanOpen.sync?'':'hidden')+'><div class="fanLine">'+
    btn('rosterDaily',daily?'关闭每日同步':'开启每日同步',daily?'off':'on')+
    (daily?'每 24 小时同步'+(statusData.rosterDue?' · 下次 '+when(statusData.rosterDue*1000):''):'每日同步已关闭')+
    btn('nav','导入粉丝与关注','imports')+'<a target="_blank" rel="noreferrer" href="https://x.com/XLOCAL_OWNER/followers">X 粉丝名单 ↗</a><a target="_blank" rel="noreferrer" href="https://x.com/XLOCAL_OWNER/following">X 关注名单 ↗</a></div>'+
    '<p>'+delta('followers','粉丝')+'　'+delta('following','关注')+'　补齐昵称 '+(r.names||0)+'，缓存头像 '+(r.images||0)+(r.retry_after?' · 最早重试 '+when(r.retry_after*1000):'')+'</p>'+
    '<p>同步使用专用 Chrome。只有完整读完且人数与主页前后计数一致，才标记离开。关系不明时显示“未知”。快捷分类统计全库，日期只筛选互动记录。时间按 UTC 统计，0 表示未观察到互动。</p></div>'
}
const fanOpen={sync:false}
let targetGroup=''
let selectionAnchor=null
function fansPanel(d){
  const scopes={all:'全部记录',followers:'关注者',following:'我关注的',mutual:'互关',ungrouped:'未分组',unnamed:'缺昵称',recent:'近 7 天变化',past:'曾离开或取关',remove:'移除候选',removed:'已移除粉丝'}
  const tab=([v,t])=>'<button data-op="scope" aria-pressed="'+(relation===v)+'" data-val="'+v+'">'+t+' <span>'+esc(d.totals[v]??'')+'</span></button>'
  const disabled=selected.size?'':' disabled'
  return '<div class="fanList"><div class="fanScopes" aria-label="快捷分类">'+Object.entries(scopes).map(tab).join('')+'</div>'+
    (relation==='remove'?'<div class="fanLine candidateInfo">仅列当前粉丝 · 手动分到「移除候选」，或「日常推友」中互动时间完整且至少 90 天未互动的账号。</div>':'')+
    (relation==='removed'?'<div class="fanLine candidateInfo">含本工具已确认移除的历史记录和手动标记的账号。保留原分组，当前关系以表格为准。</div>':'')+
    '<div class="fanLine fanActions">'+btn('selectPage','选中本页')+
    '<button data-op=selectMatching '+(d.matchedKeys?.length?'':'disabled')+'>全选筛选结果（'+d.total+' 人）</button>'+
    btn('clearSelection','清空选择')+'<strong id=selection>已选 '+selected.size+' 人</strong>'+
    '<div class="fanLine fanGrouping">'+btn('createGroup','新建分组')+
    '<label>分类到 <select id=label><option value="">选择分组</option>'+options(cfg.groups)+'</select></label>'+
    '<button data-op=group disabled>应用到勾选账号</button></div>'+
    '<div class="fanLine relationActions"><button data-op=previewUnfollow '+disabled+'>取消关注…</button><button data-op=previewRemoval '+disabled+'>移除关注者…</button></div></div>'+
    '<p id=socialState>'+esc(statusData.unfollowReview?.phase==='active'||statusData.unfollowReview?.phase==='interrupted'?'':states[statusData.social]||'')+'</p>'
}
function updateSelection(){
  if($('#selection'))$('#selection').textContent='已选 '+selected.size+' 人'
  const apply=$('.fanActions [data-op=group]')
  if(apply)apply.disabled=!selected.size||!$('#label').value
  document.querySelectorAll('.fanActions [data-op^=preview]').forEach(b=>b.disabled=!selected.size)
}
function selectFanRow(e){
  const row=e.target.closest('.fanList tbody tr')
  if(!row||e.target.closest('a,button,select,textarea'))return
  const box=row.querySelector('input[data-key]')
  if(!box)return
  // Native checkboxes already changed state before the click event.
  const checked=e.target===box?box.checked:!box.checked
  const key=box.dataset.key
  const keys=current.matchedKeys
  const from=e.shiftKey?keys.indexOf(selectionAnchor):-1
  const to=keys.indexOf(key)
  const range=from<0||to<0?[key]:keys.slice(Math.min(from,to),Math.max(from,to)+1)
  for(const k of range)checked?selected.add(k):selected.delete(k)
  selectionAnchor=key
  document.querySelectorAll('.fanList input[data-key]').forEach(x=>x.checked=selected.has(x.dataset.key))
  updateSelection()
}
function toggleFanTool(){
  fanOpen.sync=!fanOpen.sync
  $('#syncExtra').hidden=!fanOpen.sync
  const b=$('[data-op=fanToggle][data-val=sync]')
  b.textContent=fanOpen.sync?'收起详情 ▴':'同步与导入 ▾'
  b.setAttribute('aria-expanded',String(fanOpen.sync))
}
function editAccount(r){
  editing=r
  const social=/^\d+$/.test(r.id)?(r.fan===1?btn('removeFollower','移除关注者'):'')+(r.following===1?btn('unfollow','取消关注'):''):''
  $('#detail').innerHTML='<h2>'+esc(r.name||'管理账号')+'</h2>'+person(r.k)+' · ID '+esc(r.id)+
    '<p><label for=editNote>本地备注 · 首行作为关系图称呼</label></p><textarea id=editNote rows=3 maxlength=500></textarea>'+
    '<p>'+(r.id?'备注跟随数字 ID，改名或更换头像后仍可识别。':'尚未确认数字 ID，用户名改变后可能无法关联。')+' 留空保存可清除。</p>'+
    btn('saveNote','保存备注')+'<p id=editError role=status></p>'+
    (view==='fans'&&social?'<hr><p>仅操作此账号。核对预览并确认一次后，专用 Chrome 自动执行。</p>'+social:'')
  $('#editNote').value=r.note||''
  $('dialog').showModal()
}
function groupFilter(){
  const previous=$('#group').value
  $('#group').innerHTML='<option value="">全部分组</option>'+options(cfg.groups)
  $('#group').value=cfg.groups.includes(previous)?previous:''
}

function collectionDates(prefix,config={}){
  const options=Array.from($('#range').options,o=>o.outerHTML).join('').replace('全部时间','任务默认')
  return '<div class="collectionPeriod"><div class="periodBar"><label for="'+prefix+'Range">采集时段</label>'+
    '<select id="'+prefix+'Range" data-period="'+prefix+'">'+options+'</select>'+
    '<span class="datePair"><input aria-label="开始日期" type=date id="'+prefix+'Start" value="'+(config.start||'')+'"> 至 '+
    '<input aria-label="结束日期" type=date id="'+prefix+'End" value="'+(config.end||'')+'"></span>'+
    '<span class="periodNote">UTC，含首尾，可留空</span></div></div>'
}
function setPeriod(days,start,end){
  const today=Date.now()
  const date=n=>new Date(today-86400000*n).toISOString().slice(0,10)
  start.value=days?date(+days-1):''
  end.value=days?date(0):''
}
function collectionRange(prefix,preset){
  const start=$('#'+prefix+'Start'),end=$('#'+prefix+'End')
  $('#'+prefix+'Range').value=preset??(start.value||end.value?'custom':'')
  if(prefix==='auto'){
    autoConfig.range=preset
    autoConfig.start=start.value
    autoConfig.end=end.value
    $('#autoDays').disabled=!!(start.value||end.value)
  }
}
function readCollectionDates(prefix){
  const a=$('#'+prefix+'Start'), b=$('#'+prefix+'End')
  if(!a.validity.valid||!b.validity.valid)throw Error('请填写完整日期')
  if(a.value&&b.value&&a.value>b.value)throw Error('开始日期不能晚于结束日期')
  return {start:a.value,end:b.value}
}
function skipControl(id,value='off'){
  return '<label>单赞评论 <select id="'+id+'">'+[['off','全部核实（默认）'],['mutual','暂缓有来回回复的单赞评论'],['direct','暂缓所有上级作者明确的单赞评论']].map(([v,t])=>'<option value="'+v+'" '+(v===value?'selected':'')+'>'+t+'</option>').join('')+'</select></label><small>仅影响自动选帖。推测可能出错，不计入真实点赞。</small>'
}
const autoConfig={mode:'parents',rounds:60,days:30,limit:6,parallel:1,start:'',end:'',handle:'',skip:'off'}
const webModes={account:'指定账号 · 主页和回复',parents:'补中间评论（推荐）',favorites:'我的喜欢 · 同步新点赞并匹配存档',profiles:'我给谁点赞 · 扫描高互动账号主页',detail:'别人回复我（含评论）',likes:'按帖补点赞人（耗时）',feed:'我的回复时间线',context:'补查我回复的上下文',all:'综合补采'}
const commonModes={auto:['parents','detail','likes','favorites'],x:['bridges','incoming','likers','authors']}
const expandedModes={auto:false,x:false}
function modeOptions(prefix,selected){
  const names=prefix==='auto'?webModes:apiModes
  const common=commonModes[prefix]
  const option=v=>'<option value="'+v+'" '+(v===selected?'selected':'')+'>'+esc(names[v])+'</option>'
  return common.map(option).join('')+(expandedModes[prefix]?'<optgroup label="其他任务">'+Object.keys(names).filter(k=>!common.includes(k)).map(option).join('')+'</optgroup>':'')
}
function modeControl(prefix,selected){
  if(!commonModes[prefix].includes(selected))expandedModes[prefix]=true
  return '<select aria-label="采集任务" id="'+prefix+'Mode">'+modeOptions(prefix,selected)+'</select>'+
    '<label><input type=checkbox data-more-modes="'+prefix+'" '+(expandedModes[prefix]?'checked':'')+'>更多任务</label>'
}
function autoExplanation(mode){
  return ({parents:'只查缺失的上级帖子，优先补你们之间断开的回复。',detail:'查本人帖子下缺少的回复。已完整或仍在冷却期的页面会跳过。',likes:'按缺口补点赞名单，已有完整名单的帖子会跳过。',favorites:'用我的喜欢页补存档中仍缺失的作者和新点赞。',all:'先读取本人时间线，再轮流检查点赞和回复。存档完整时通常无需运行。',feed:'仅在本人帖子有缺漏时使用。',context:'从本人评论向上核对对话上下文。'})[mode]||''
}
function autoPanel(){
  const task=statusData.automatic||{}
  const names=webModes
  const account=autoConfig.mode==='account'
  const states={blank:'未识别目标帖，已跳过',timeout:'单页超时，已跳过',page_error:'单页加载错误，已跳过',REPEATED_NETWORK_ERRORS:'连续 5 页超时或加载出错，请检查网络',PAGE_RATE_LIMIT:'网页提示访问频率过高，已暂停',not_found:'找不到该页，已跳过',PAGE_REDIRECT:'跳转到非目标页面，已停止',FAVORITES_REDIRECT:'未进入本人喜欢页，请检查保留的辅助标签',FAVORITES_EMPTY:'没有识别到帖子，请检查喜欢页是否为空或加载失败',scrolling:'正在下滑',queued:'已排队',loading:'正在加载',saving:'正在保存',observed:'本页已记录',unresolved:'本页未识别',finished:'本批结束',no_candidates:'当前无待查项',paused:'已暂停',stopped:'已停止',AUTH_REQUIRED:'请在专用 Chrome 登录本人账号，完成验证后再启动',LOCAL_COOLDOWN:'本地冷却中',SERVER_HTTP_429:'服务器限流，已暂停',DOM_PARSE_FAILED:'连续未识别，已停止',PAGE_UNAVAILABLE:'页面不可用或受限',NETWORK_ERROR:'网络或页面读取异常'}
  return panel('<h2>按需补采 · 专用 Chrome</h2><p>先'+btn('nav','导入 X 存档','imports')+'，自动匹配已有回复和点赞作者。已导入的本人帖子无需再扫时间线。要看谁回应了你，优先补回复，再补点赞人。</p>'+
    (statusData.version&&statusData.version!=='5.13.0'?'<p>请重启程序以加载新版本</p>':'')+modeControl('auto',autoConfig.mode)+
    '<div id=autoSkipBox '+(['likes','all'].includes(autoConfig.mode)?'':'hidden')+'>'+skipControl('autoSkip',autoConfig.skip)+'</div>'+
    '<div id=autoProfiles '+(autoConfig.mode==='profiles'||account?'':'hidden')+'><label>指定账号 <input id=autoHandle maxlength=16 placeholder="' + (account?'必填 @用户名':'留空按互动量选人') + '" value="'+esc(autoConfig.handle)+'"></label><span id=accountHelp '+(account?'':'hidden')+'><p>必填一个公开账号。先滚动主页和「回复」各一页，按发帖日期筛选，再补查该账号缺少上级或回复的帖子。每批数量仅限制详情页，0 为全部。详情可能包含范围外的上文和其他人回复。不调用付费 API。</p></span><p id=profileHelp '+(account?'hidden':'')+'>每页对应一个账号。最近天数填 0 可滚动主页及回复，指定日期则搜索该时段帖子。逐个匹配我的点赞存档，只补作者未知的同 ID 帖子。自动选人 24 小时内跳过查过的账号，指定账号可重查。最多观察 14 轮。</p></div>'+
    collectionDates('auto',autoConfig)+
    '<div id=autoFavorites '+(autoConfig.mode==='favorites'||account?'':'hidden')+'><label>最多观察 <input id=autoRounds type=number min=0 max=9999999999 required value="'+autoConfig.rounds+'"> 轮（0 为不限）</label>'+btn('autoAll','不限轮数','rounds')+'<span id=favoriteHelp '+(account?'hidden':'')+'><p>单页从顶部向下滚动。读取已点赞的帖子并补齐存档作者。自动下滑按发帖日期筛选，补近期点赞建议清空日期，以免漏掉旧帖。连续多轮无进展会停止，重复启动会跳过已匹配记录。</p>'+manualFavorites()+'</span></div>'+
    '<div id=autoFields '+(['feed','favorites'].includes(autoConfig.mode)?'hidden':'')+'><label id=recentDays '+(account?'hidden':'')+'>最近 <input id=autoDays '+(autoConfig.start||autoConfig.end?'disabled':'')+' type=number min=0 max=3650 required value="'+autoConfig.days+'"> 天（0 为全部，最多 3650）</label>'+
    '<label>每批数量 <input id=autoLimit type=number min=0 max=9999999999 required value="'+autoConfig.limit+'"> 页（0 为全部）</label>'+btn('autoAll','全部待查','limit')+
    '<label>同时采集 <select id=autoParallel>'+[1,2,3].map(n=>'<option value="'+n+'" '+(n===autoConfig.parallel?'selected':'')+'>'+n+' 页</option>').join('')+'</select></label>'+
    '<p>每批数量填 0 会查完启动时符合日期和筛选条件的队列。多个标签页共用总数。长时间采集请保持电脑唤醒和专用 Chrome 开启。找不到的帖子页单独跳过，通常 24 小时后可重查。空白或单页超时跳过，未确认零回复。遇限流、登录验证或连续 5 页网络超时或加载错误会停止。</p></div>'+
    btn('automatic','开始 / 下一批')+btn('pauseAutomatic','暂停本批补采')+btn('close','停止补采并关闭专用窗口')+
    '<p id=autoExplanation>'+esc(autoExplanation(autoConfig.mode))+'</p>'+
    '<strong>'+esc(states[task.state]||task.state||'尚未启动')+(task.page?' · '+esc(({account_home:'账号主页',account_replies:'账号回复',account_detail:'对话详情'})[task.page]||names[task.page]||task.page):'')+'</strong> · 已检查 '+(task.processed||0)+' / '+(task.planned||0)+' 页'+(task.mode==='account'&&task.page!=='account_detail'?' · 第 '+(task.round||0)+' 轮':'')+((task.blank||task.timeout||task.unresolved||task.page_error)?' · 未识别 '+((task.blank||0)+(task.unresolved||0))+' 页 · 超时 '+(task.timeout||0)+' 页 · 加载出错 '+(task.page_error||0)+' 页':'')+(task.not_found?' · 其中找不到并跳过 '+task.not_found+' 页（最近一次 '+esc(task.last_missing==='POST_MISSING'?'网页未找到内容':task.last_missing==='LIKES_REDIRECT'?'名单跳回原帖':task.last_missing)+'）':'')+(task.skipped?' · 已补齐或其他渠道正在处理，跳过 '+task.skipped+' 页':'')+(['profiles','favorites'].includes(task.mode)?'':' · 本批观察到 '+(task.likes||0)+' 个点赞账号记录、'+(task.replies||0)+' 条带上级的帖子（含重复和上下文）')+
    (task.mode==='favorites'?'<p>已观察 '+(task.round||0)+' / '+(task.rounds===0?'不限':task.rounds)+' 轮 · 下滑 '+(task.scrolls||0)+' 次 · 扫描 '+(task.scanned||0)+' 帖 · 新增 '+(task.added||0)+' 条点赞 · 本批新增匹配 '+(task.matched||0)+' 条作者记录。本批结束不代表历史已全部读完。</p>':'')+
    (task.mode==='profiles'?'<p>已浏览 '+(task.scanned||0)+' 条帖子 · 新匹配 '+(task.matched||0)+' 条点赞作者</p>':'')+
    (task.retry_after?'<p>最早重试时间 '+esc(new Date(task.retry_after*1000).toLocaleString())+'</p>':''))
}
function manage() {
  const c = cfg
  if(view==='paid')return paidPanel()+progressPanel()
  if (view === 'tasks') return autoPanel()+progressPanel()+panel('<h2>日常采集与 Chrome 被动观察</h2>' + btn('task', '启动 / 继续', 'running') + btn('task', '暂停全部采集', 'paused') + btn('task', '停止全部采集', 'stopped') + '<p>暂停和停止保留待同步队列。辅助浏览器仅在手动开启后运行，停止任务也会关闭辅助窗口。</p>' + btn('open', '开启辅助 Chrome') + btn('close', '关闭辅助 Chrome') + '<details id=collectorDiagnostics><summary>运行诊断</summary>'+fmt(statusData)+'</details>')
  if (view === 'imports') return panel(
    '<h2>导入 X 官方存档</h2><p>解压从 X 下载的存档，粘贴存档文件夹或其中 data 目录的完整路径。完整导入后会离线匹配点赞作者，不调用付费 API。</p>'+
    '<p>可导入账号、帖子、回复、喜欢和关注关系。也可以单独选择 follower.js 或 following.js。需在同一目录保留原始 account.js 供程序核对账号。</p>'+
    '<label for=path>存档路径</label><br><input id=path placeholder="解压后的存档目录或存档 JS 文件">'+btn('import','开始导入')+
    '<p><label><input type=checkbox id=complete>已核实这是最新完整名单，允许将名单中缺失的账号标记为离开</label></p>'+
    '<h2>存档导入记录</h2>'+(c.history.length?c.history.map(x=>'<details><summary>'+esc(x.source+' · '+x.at)+'</summary>'+fmt(JSON.parse(x.report))+'</details>').join(''):'<p>暂无导入记录</p>'))
  if (view === 'backup') return panel(btn('backup', '立即完整备份') + btn('check', '完整性检查') + '<p>恢复前自动备份现库。仅恢复 5.0 数据，不含登录配置。</p><select id=restore>' + options(c.backups) + '</select>' + btn('restore', '恢复所选备份'))
  if (view === 'settings') return panel('<h2>扩展配对</h2><input readonly type=password id=code value="' + esc(c.token) + '">' + btn('copy', '复制配对码') + '<h2>互动权重</h2>' + Object.entries(c.weights).map(([k, v]) => '<label>' + labels[k] + ' <input type=number min=0 step=.1 id="w' + k + '" value="' + v + '"></label>').join('') + btn('weights', '保存权重') + '<p>同日同类第 n 次按 1/√n 计，按实际互动日期指数衰减。未知时间不衰减、不计天数。连续奖励从第二天开始。双方各至少 5 次回复算高频。评分仅表示已观察的互动强度。</p>')
}
async function render() {
  const id = ++serial,
    host = $('#content')
  document.body.classList.toggle('fansView',view==='fans')
  $('#rosterStatus').hidden=view!=='fans'
  if(view==='fans'){
    $('#rosterStatus').innerHTML=rosterStatus()
  }
  $('#q').placeholder='账号、昵称、ID 或备注'
  showNavigation()
  reviewStatus()
  $('#filters').hidden = ['tasks', 'paid', 'imports', 'backup', 'debug', 'settings'].includes(view)
  $('#fan').parentElement.hidden=$('#group').hidden=accountView()
  $('#facetMenu').hidePopover()
  $('#monthFilter').hidden = view !== 'monthly'
  $('#conversationFilters').hidden=view!=='chains'
  $('#roundFilters').hidden=$('#chainMode').value!=='conversations'
  $('#periodPicker').hidden = $('#dates').hidden = $('#range').hidden = view === 'monthly'
  if (view === 'debug') {
    const d = await api('debug')
    if (id === serial) host.innerHTML = panel('<h2>策略命中率</h2>' + table(d.stats, ['page', 'strategy', 'ok', 'failed', 'rate', 'reason'], true) + '<h2>最近日志</h2>' + d.logs.map(x => '<pre>' + esc(JSON.stringify(x)) + '</pre>').join(''))
    return
  }
  if ($('#filters').hidden) {
    const diagnosticsOpen=$('#collectorDiagnostics')?.open, progressOpen=$('#jobDetails')?.open
    host.innerHTML = manage();
    if(diagnosticsOpen&&$('#collectorDiagnostics'))$('#collectorDiagnostics').open=true
    if(view==="paid")setupPaid()
    if(view==='tasks')collectionRange('auto',autoConfig.range)
    if(view==='paid')collectionRange('x')
    if(view==="tasks"||view==="paid")showProgress()
    return
  }
  const d = view==='monthly' ? await monthlyTable(params()) : await api('table?' + params())
  if (id !== serial) return
  if($("#periodPicker").classList.contains("pending")||(!$("#start").value&&!$("#end").value))showPeriod()
  current = d
  if(!selected.size)selectionAnchor=null
  let html = view==='fans'?fansPanel(d):''
  if(view==='chains')html=d.starts?conversationSummary(d):panel('<strong>三段回复链</strong>　我的帖子 → 对方的回复 → 我的再回复。仅列出有两条直接上级证据的往来。日期筛选要求三条均在范围内，跨期请选全部时间。')
  if(view==='others')html='<p>包括已识别作者的其他账号主帖和评论。作者待确认的帖子请在「全部帖子与上下文」查看。</p>'
  if(view==='givenLikes')html+=panel('<h2>同步我的点赞</h2>'+manualFavorites()+'全库存档按帖子 ID 自动关联。使用本人 tweets.js 中成对的回复和媒体来源 ID 补充未知作者，保留冲突。<p><input id=archivePath placeholder="解压后的 X 存档目录">'+btn('archiveAuthors','匹配存档作者')+'</p>'+btn('favorites','自动下滑我的喜欢')+btn('profiles','扫描高互动账号主页')+btn('nav','X API 补采（付费）','paid'))
  if (view==='givenLikes')html+=panel('筛选结果 '+d.total+' 条 · 已识别账号 '+d.known+' 条。入库时间不计作实际点赞时间。')
  if (view==='receivedLikes') html+=panel('筛选结果 '+d.total+' 条 · 已识别账号 '+d.known+' 条。存档和点赞名单通常没有点赞时间。首次入库是本机记录时间，不能用于推算点赞月份。时间未知且没有帖子日期的记录仅在「全部时间」显示。保留待核记录，排行榜会排除冲突和本人自赞。')
  if (view==='monthly') html = monthChart(d)
  if (view==='likes') html = panel('这里按互动归属列出参与分析的点赞。原始名单、我的点赞存档和作者补全请到「点赞分析」查看。'+btn('nav','查看点赞分析','likedPosts'))
  if (view === 'overview') {
    const n = Object.values(d.coverage).reduce((a, b) => a + b, 0)
    html = '<div class=grid>' + [
      ['已索引帖子及上下文', n, 'posts'],
      ['仅有点赞 ID',d.placeholders||0,'givenLikes'],
      ['筛选期帖子', d.posts, 'posts'],
      ['互动证据', d.events, 'events'],
      ...Object.entries(d.coverage).map(([k, v]) => [k, v, 'posts'])
    ].map(([t, v, a]) => '<button data-op="card" data-val="' + a + '" data-filter="' + (t in d.coverage ? t : '') + '">' + t + '<b>' + v.toLocaleString() + '</b></button>').join('') + '</div><p>全库关系确认率 ' + ((d.coverage.CONFIRMED || 0) * 100 / (n || 1)).toFixed(1) + '% · 扩展待同步 ' + (statusData.pending_records ?? '未知') + ' · ' + esc(statusData.current_task) + '</p><h2>互动排行</h2><p>下方筛选仅影响账号表和导出。自动分类随所选时段的互动变化，不会修改手动分组。</p>'
  }
  if(view==='overview')html+=accountBar()
  const key = view==='chains'&&d.starts?'conversations':fields[view] ? view : ({
    likes: 'events',
    main: 'posts',
    comments: 'posts',
    others: 'posts'
  } [view] || 'rank')
  if(view==='givenLikes')html+='<p>默认按首次入库时间倒序。网页补录没有准确点赞时间时按入库日期筛选，存档按原帖日期筛选（UTC）。</p>'
  else if(view!=='likedPosts'&&view!=='fans'&&view!=='network'&&!d.starts)html += view==='monthly'?'<p>两个月内有记录的账号共 '+d.total+' 个 · 明细包含两个月的证据</p>':'<p>共 ' + d.total + ' 条 · UTC · 未知点赞时间按帖子日期筛选，不计入实际互动天数。0 表示未观察到。</p>'
  const fanColumns='k name note '+(relation==='recent'?'recent ':'')+'fan following group label total last id'
  html += view==='likedPosts'?groupedLikes(d):view === 'network' ? network(d.rows) : table(d.rows, (view==='fans'?fanColumns:fields[key]).split(' '))
  if(view==='fans')html+='</div>'
  host.innerHTML = html + (d.rows.length ? btn('prev', '上一页') + ' ' + (offset + 1) + ' – ' + (offset + d.rows.length) + ' ' + btn('next', '下一页') : '<p>没有符合条件的记录。</p>')
  if(view==='fans'){ $('#label').value=targetGroup;updateSelection() }
}
function conversationSummary(d){
  const {me=0,other=0,unknown=0}=d.starts
  const rate=me+other?(100*me/(me+other)).toFixed(1)+'%':'—'
  return panel('<div class="conversationStats">'+
    [['我主动',me],['对方主动',other],['发起待核实',unknown],['我主动占比',rate],['最长连续往来',d.longest+' 轮']].map(([label,value])=>'<div>'+label+'<b>'+value+'</b></div>').join('')+
    '</div><p>当前筛选共 '+d.total+' 条对话分支。首个直接回复者为发起方，同一首条回复只计一次，待核实不计入占比。双方各回一次算一轮，起始帖不计。</p>'+
    '<small>按首次可见回复日期筛选（UTC），保留跨期后续。末尾仅反映本地记录，漏采或删除都可能造成回复缺口。点「明细」查看完整顺序。</small>')
}
function conversationDetail(r){
  const author=side=>side==='me'?'我':person(r.k)
  $('#detail').innerHTML='<h2>双向对话 · '+r.rounds+' 轮</h2><p>'+col('starter',r.starter)+' · '+r.replyCount+' 条连续回复 · '+col('pending',r.pending)+(r.gap?' · 末帖仍有回复待补查':'')+'</p>'+
    '<ol class="conversationPath">'+r.path.map((post,i)=>'<li><strong>'+(i?'第 '+Math.ceil(i/2)+' 轮':'起始帖')+'</strong> '+author(post.author)+'　'+esc(post.at||'时间未知')+'　'+link(post.i)+'</li>').join('')+'</ol>'
  $('dialog').showModal()
}
function postDetails(r,d){
  const replies=d.directReplies||[]
  const people=d.likes.map(l=>'<div>'+person(l.b)+' '+esc(current.users[l.b]?.name||'')+'</div>').join('')
  const thread=replies.map(reply=>'<div>'+person(reply.u)+'　'+link(reply.i)+'　'+esc(reply.created||'时间未知')+'</div>').join('')
  return '<h2>帖子明细</h2>'+person(r.u)+'　'+link(r.i)+
    '<h3>已记录点赞人 · '+d.likes.length+'</h3><div class="likers">'+(people||'暂无名单')+'</div>'+
    '<h3>直接回复 · '+replies.length+'</h3>'+
    (replies.length!==r.knownReplies?'<p>已知回复共 '+r.knownReplies+' 条，下面只显示所选日期内的回复。</p>':'')+
    (thread||'暂无符合条件的直接回复')
}
async function detail(n) {
  const request=serial
  const r = current.rows[n],
    p = params()
  if(view==='chains'&&r.path)return conversationDetail(r)
  if(view==='monthly')return monthDetail(current.evidence.get(r.k),r.k+' · '+current.previous+' / '+current.month)
  for (const k of ['i', 'k', 'target'])
    if (r[k] && (k !== 'target' || r.ids)) p.set(k, r[k])
  const d = await api('detail?' + p)
  if(request!==serial)return
  for (const [key, u] of Object.entries(d.users)) current.users[key] ??= u
  if(view==='network'&&networkDirection!=='both'){
    d.events=d.events.filter(e=>['sent','given'].includes(e.action)===(networkDirection==='out'))
  }
  $('#detail').innerHTML = '<h2>互动证据'+(view==='network'?' · '+networkModes[networkDirection]:'')+'</h2>' + person(r.k || r.u) + ' ' + esc(r.name || '') + ' ' + esc(r.id || '') + (r.parts ? '<h3>评分贡献</h3>' + Object.entries(r.parts).map(([k, v]) => esc((view==='network'?{onRoot:'回复主帖',onComment:'其他回复',main:'主帖赞',comments:'其他赞'}[k]:null)||labels[k]||k) + ' ' + v).join(' · ') : '') + fmt(Object.fromEntries(Object.entries(r).map(([k, v]) => [labels[k] || k, v]))) + table(d.events, fields.events.split(' '), true) + fmt({
    历史用户名: d.aliases,
    关系变化: d.history,
    帖子来源: d.evidence,
    点赞记录: d.likes
  })
  if(pageFor(view)==='posts'){
    const box=$('#detail')
    box.innerHTML=postDetails(r,d)+'<details><summary>查看互动证据与原始记录</summary>'+box.innerHTML+'</details>'
  }
  $('dialog').showModal()
}
async function output(kind) {
  const p = params();
  p.set('limit', 0);
  p.set('offset', 0)
  const source=view==='chains'?p.get('view'):view
  const result = view==='monthly'?await monthlyTable(p):await api('table?' + p)
  let rows=result.rows.map(({note,...row})=>row)
  if(source==='likedPosts'){
    rows=rows.map(({members,...post})=>({...post,members:members.map(k=>{
      const u=result.users[k]
      return {id:u.id,handle:u.handle,name:u.name,k}
    })}))
    if(kind==='csv')rows=rows.flatMap(({members,...post})=>(members.length?members:[{id:'',handle:'',name:'',k:''}]).map(u=>({...post,...u})))
  }
  let data = JSON.stringify(rows, null, 2)
  if (kind === 'csv') {
    const keys = Object.keys(rows[0] || {})
    const cell = v => {
      let s = typeof v === 'object' ? JSON.stringify(v) : String(v ?? '');
      if (/^\s*[=+@-]|^\d{15,}/.test(s)) s = "'" + s;
      return '"' + s.replaceAll('"', '""') + '"'
    }
    data = '\ufeff' + [keys.map(k => labels[k] || k), ...rows.map(r => keys.map(k => r[k]))].map(r => r.map(cell).join(',')).join('\r\n')
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([data]));
  a.download = source + '.' + kind;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000)
}
async function click(e) {
  if(view==='fans')selectFanRow(e)
  const b = e.target.closest('[data-op],button');
  if (!b) return
  const op = b.dataset.op || b.id,
    v = b.dataset.val
  let body = {
    op
  }
  const step = view === 'network' ? networkCount : 40
  if(['xPlan','xRun','xStop'].includes(op))return paidAction(op)
  if (op === 'theme') {
    localStorage.dark = document.body.classList.toggle('dark');
    return
  }
  if(['previewUnfollow','previewRemoval','excludeMutual','startReview','stopUnfollowReview'].includes(op))return reviewAction(op,b)
  if(op==='fanToggle')return toggleFanTool()
  if(op==='dismissReview'){
    dismissedReview=true
    reviewStatus()
    return
  }
  if(op==='autoAll'){
    const field=v==='rounds'?'#autoRounds':'#autoLimit'
    autoConfig[v]=0
    $(field).value=0
    return
  }
  if(op==='refreshProgress')return showProgress(true)
  if(op==='profiles'||op==='favorites'){
    Object.assign(autoConfig,{mode:op,days:0,start:'',end:'',handle:'',limit:6,parallel:1})
    view='tasks'
    return render()
  }
  if(op==='networkCountApply'){
    const input=$('#networkCount')
    if(!input.reportValidity())return
    networkCount=input.valueAsNumber
    localStorage.networkCount=String(networkCount)
    offset=0
    return render()
  }
  if(op==='networkZoom'){
    const svg=$('svg.network'), box=svg.parentElement
    const zoom=box.classList.toggle('zoomed')
    svg.style.width=zoom?Math.max(svg.viewBox.baseVal.width,box.clientWidth*1.35)+'px':''
    box.scrollLeft=(box.scrollWidth-box.clientWidth)/2
    box.scrollTop=(box.scrollHeight-box.clientHeight)/2
    b.textContent=zoom?'查看全图':'放大查看'
    return
  }
  if(op==='networkDirection'){networkDirection=v;desc=true;offset=0;return render()}
  if(op==='networkMetric'){sort=v;desc=true;offset=0;return render()}
  if(op==='scope'){
    setScope(v); selected.clear();offset=0
    return render()
  }
  if(op==='facet')return openFacet(b,v)
  if(op==='cancelFacet')return $('#facetMenu').hidePopover()
  if(['applyFacet','clearFacet','resetFacets'].includes(op)){
    const menu=$('#facetMenu'),key=menu.dataset.field
    if(op==='resetFacets'){
      if(menu.matches(':popover-open'))menu.hidePopover()
      choices={}
      relation='all'
    }else{
      const items=[...menu.querySelectorAll('.facetList input')]
      const values=items.filter(x=>x.checked&&!x.parentElement.hidden).map(x=>x.value)
      if(op==='clearFacet'||values.length===items.length)delete choices[key]
      else choices[key]=values
      if(view==='fans' && (relation in presets||relation==='all')){
        relation=Object.keys(presets).find(k=>['fan','following'].every(f=>
          JSON.stringify(choices[f])===JSON.stringify(presets[k][f])))||'all'
      }
    }
    selected.clear();offset=0
    return render()
  }
  if(op==='selectPage'||op==='selectMatching'||op==='clearSelection'){
    selectionAnchor=null
    if(op!=='selectPage')selected.clear()
    if(op==='selectMatching')current.matchedKeys.forEach(k=>selected.add(k))
    document.querySelectorAll('input[data-key]').forEach(x=>{
      if(op==='selectPage')selected.add(x.dataset.key)
      x.checked=selected.has(x.dataset.key)
    })
    updateSelection()
    return
  }
  if(op==='edit')return editAccount(current.rows[+v])
  if(op==='saveNote'){
    b.disabled=true
    try{
      await api('action',{op:'group',keys:[editing.k],note:$('#editNote').value.trim()})
      $('dialog').close()
      notice('已保存本地备注')
      return render()
    }catch(error){$('#editError').textContent=error.message}
    finally{b.disabled=false}
    return
  }
  if(op==='removeFollower'||op==='unfollow'){
    b.disabled=true
    try{await reviewAction(op,b)}
    catch(error){$('#editError').textContent=error.message}
    finally{b.disabled=false}
    return
  }
  if(op==='createGroup'){
    const label=prompt('输入本地分组名称（最多 32 字）')?.trim()
    if(!label)return
    await api('action',{op,label})
    cfg=await api('settings')
    groupFilter()
    targetGroup=label
    await render()
    return notice('已创建分组。勾选账号后点击「应用到勾选账号」。')
  }
  if (op === 'detail') return detail(+v)
  if (op === 'undated') return monthDetail(current.undated,'时间未知 · 未计入月度变化')
  if (op === 'monthPick') {$('#month').value=v;offset=0;return render()}
  if (op === 'copy') {
    await navigator.clipboard.writeText(cfg.token);
    notice('已复制');
    return
  }
  if (['json', 'csv'].includes(op)) return output(op)
  if (op === 'tab'){
    if(v===view)return
    view=v
    offset=0
    sort=''
    desc=true
    notice('')
    return render()
  }
  if (op === 'nav' || op === 'card') {
    choices={}
    if(v==='fans'||view==='fans'){
      $('#fan').checked=false;$('#group').value='';setScope('all')
    }
    targetGroup=''
    view = v;
    offset = 0;
    sort = '';
    if(v==='network'||v==='givenLikes')desc=true;
    selected.clear();
    notice('');
    $('#q').value = b.dataset.filter || ''
    if (op === 'card' && b.dataset.filter) {
      $('#start').value = $('#end').value = $('#range').value = '';
      $('#fan').checked = false;
      $('#group').value = ''
    }
    if (['settings', 'imports', 'backup'].includes(view)) cfg = await api('settings')
  } else if (op === 'apply') {
    if(view==='fans')selected.clear()
    offset = 0;
    localStorage.dates = JSON.stringify([$('#start').value, $('#end').value])
  } else if (op === 'sort') {
    selectionAnchor=null
    desc = sort === v ? !desc : true;
    sort = v;
    offset = 0
  } else if (op === 'next') {
    if (offset + step < current.total) offset += step
  } else if (op === 'prev') offset = Math.max(0, offset - step)
  else if (op) {
    if(op==='rosterDaily')body.enabled=v==='on'
    if(op==='automatic'){
      const mode=$('#autoMode').value
      Object.assign(body,readCollectionDates('auto'))
      body.mode=mode
      if(['account','profiles'].includes(mode))body.handle=$('#autoHandle').value
      if(['likes','all'].includes(mode))body.skip=$('#autoSkip').value
      if(['account','favorites'].includes(mode)){
        if(!$('#autoRounds').validity.valid)return notice('观察轮数请填 0 或最多 10 位的正整数')
        body.rounds=$('#autoRounds').valueAsNumber
      }
      if(!['favorites','feed'].includes(mode)){
        for(const [id,key,label] of [['autoDays','days','最近天数'],['autoLimit','limit','每批数量']]){
          const input=$('#'+id)
          if(input.disabled)continue
          if(!input.validity.valid){
            input.focus()
            return notice(label+'请填写 '+input.min+'～'+input.max+' 的整数')
          }
          body[key]=input.valueAsNumber
        }
        body.parallel=Number($('#autoParallel').value)
      }
    }
    if (op === 'task') body.task = v
    if (op === 'restore') {
      body.name = $('#restore').value;
      if (!body.name || !confirm('确认用所选备份恢复当前数据库？')) return
    }
    if(op==='archiveAuthors')body.path=$('#archivePath').value
    if (op === 'import') {
      body.path = $('#path').value;
      body.complete = $('#complete').checked
    }
    if (op === 'group') {
      if (!selected.size) return notice('请勾选账号');
      body.keys = [...selected];
      body.group = $('#label').value || null;
      if(!body.group)return notice('请选择目标分组')
      if(selected.size>1&&!confirm('将所选 '+selected.size+' 个账号归入「'+body.group+'」？包含其他页的选择。'))return
    }
    if (op === 'weights')
      for (const k in cfg.weights) body[k] = Number($('#w' + k).value)
    notice('处理中…');
    const result = await api('action', body)
    notice(typeof result==='string'?result:JSON.stringify(result,null,2));
    selected.clear();
    if(op==='group')targetGroup=''
    cfg = await api('settings')
  } else return
  await render()
}
const fail = e => notice(e.message)
function highlightNetworkEdge(e){
  const peer=e.target.closest('svg.network .peer')
  if(!peer||(e.relatedTarget instanceof Node&&peer.contains(e.relatedTarget)))return
  const svg=peer.ownerSVGElement
  const active=e.type==='pointerover'||e.type==='focusin'
  svg.querySelectorAll('.networkEdge')[Number(peer.dataset.val)].classList.toggle('highlight',active)
}
for(const event of ['pointerover','pointerout','focusin','focusout']){
  document.addEventListener(event,highlightNetworkEdge)
}
document.onclick = e => click(e).catch(fail)
document.addEventListener('mousedown',e=>{
  if(e.shiftKey&&e.target.closest('.fanList tbody td')&&!e.target.closest('a,button,input'))e.preventDefault()
})
document.onchange = e => {
  const prefix=e.target.dataset.moreModes
  if(prefix){
    expandedModes[prefix]=e.target.checked
    const select=$('#'+prefix+'Mode'),previous=select.value
    select.innerHTML=modeOptions(prefix,previous)
    if(select.value!==previous)select.dispatchEvent(new Event('change',{bubbles:true}))
    return
  }
  if(e.target.closest('#conversationFilters')){
    offset=0
    if(e.target.id==='chainMode'){sort='';desc=true}
    return render().catch(fail)
  }
  if(e.target.id==='label'){targetGroup=e.target.value;updateSelection();return}
  if(e.target.dataset.period){
    const prefix=e.target.dataset.period,days=e.target.value
    const start=$('#'+prefix+'Start'),end=$('#'+prefix+'End')
    setPeriod(days,start,end)
    collectionRange(prefix,days)
    if(prefix==='x')resetPaid()
    showProgress()
    return
  }
  if(['autoStart','autoEnd','xStart','xEnd'].includes(e.target.id))collectionRange(e.target.id.startsWith('auto')?'auto':'x')
  if(e.target.id==='autoMode'){
    autoConfig.mode=e.target.value
    $('#autoExplanation').textContent=autoExplanation(autoConfig.mode)
    if(autoConfig.mode==='profiles' && !autoConfig.start && !autoConfig.end){autoConfig.days=0;$('#autoDays').value=0}
    $('#autoFields').hidden=['feed','favorites'].includes(autoConfig.mode)
    const account=autoConfig.mode==='account'
    $('#autoFavorites').hidden=!account && autoConfig.mode!=='favorites'
    $('#accountHelp').hidden=!account
    $('#profileHelp').hidden=$('#recentDays').hidden=$('#favoriteHelp').hidden=account
    $('#autoHandle').placeholder=account?'必填 @用户名':'留空按互动量选人'
    $('#autoProfiles').hidden=!account && autoConfig.mode!=='profiles'
    $('#autoSkipBox').hidden=!['likes','all'].includes(autoConfig.mode)
  }
  if(e.target.id==='autoRounds')autoConfig.rounds=e.target.value
  if(e.target.id==='autoHandle')autoConfig.handle=e.target.value
  if(e.target.id==='autoSkip')autoConfig.skip=e.target.value
  if(e.target.id==='autoParallel') autoConfig.parallel=Number(e.target.value)
  if(e.target.id==='autoDays') autoConfig.days=e.target.value
  if(e.target.id==='autoLimit') autoConfig.limit=e.target.value
}
document.addEventListener('keydown',e=>{
  if(e.target.id==='networkCount'&&e.key==='Enter')return $('[data-op=networkCountApply]').click()
  if(e.target.matches('.network [data-op]')&&['Enter',' '].includes(e.key)){
    e.preventDefault()
    e.target.dispatchEvent(new MouseEvent('click',{bubbles:true}))
  }
})
function showPeriod(pending=false){
  $('#range').value=$('#start').value||$('#end').value?'custom':''
  $('#dateHint').textContent=pending?'日期已改，点查询应用':'点日历改日期，再点查询'
  $('#periodPicker').classList.toggle('pending',pending)
}
for(const id of ['#start','#end'])$(id).addEventListener('input',()=>showPeriod(true))
$('#range').onchange = e => {
  $("#periodPicker").classList.remove("pending")
  $("#dateHint").textContent="点日历改日期，再点查询"
  setPeriod(e.target.value,$('#start'),$('#end'))
  $('#apply').click()
}
$('#q').onkeydown = e => {
  if (e.key === 'Enter') $('#apply').click()
}
async function init() {
  $('#month').value=new Date().toISOString().slice(0,7)
  $('#month').onchange=()=>{offset=0;render().catch(fail)}
  document.body.classList.toggle('dark', localStorage.dark === 'true')
  $('nav').innerHTML=Object.entries(sections).map(([title,keys])=>
    '<div class="navGroup"><h3>'+title+'</h3>'+keys.map(k=>btn('nav',pages[k],k)).join('')+'</div>'
  ).join('')
  cfg = await api('settings');
  $('#group').innerHTML = '<option value="">全部分组</option>' + options(cfg.groups);
  [$('#start').value, $('#end').value] = JSON.parse(localStorage.dates || '["",""]')
  showPeriod()
  const live = new EventSource('/api/live')
  live.onerror = () => $('#state').textContent = '本机服务断开，正在重连'
  live.onmessage = e => {
    const prev = statusData;
    statusData = JSON.parse(e.data)
    reviewStatus()
    if (prev.stamp && prev.stamp !== statusData.stamp) location.reload()
    $('#state').textContent = (statusData.extension_connected ? '● 扩展在线' : '○ 扩展离线') + (statusData.current_task==='running'?' · 采集中':statusData.current_task==='paused'?' · 已暂停':' · 已停止') + ' · ' + (statusData.current_page || '本地分析') + ' · ' + statusData.total_posts + ' ID'
    if(view==='fans')$('#rosterStatus').innerHTML=rosterStatus()
    if($('#socialState'))$('#socialState').textContent=['active','interrupted'].includes(statusData.unfollowReview?.phase)?'':states[statusData.social]||''
    const synced=statusData.unfollowReview?.confirmed>0 &&
      (prev.unfollowReview?.confirmed!==statusData.unfollowReview.confirmed ||
       prev.unfollowReview?.phase==='active'&&statusData.unfollowReview.phase!=='active')
    if(view==='fans'&&synced&&!selected.size)return render().catch(fail)
    if(view==='fans'&&(document.activeElement?.closest('#filters,.fanActions')||$('#facetMenu').matches(':popover-open')))return
    if(['archivePath','networkCount'].includes(document.activeElement?.id))return
    if(view==='tasks' && document.activeElement?.id?.startsWith('auto'))return
    if (['debug', 'tasks'].includes(view) || prev.revision && (prev.revision !== statusData.revision || prev.clock !== statusData.clock) && !$('#filters').hidden && !selected.size) render().catch(fail)
  }
  await render()
}
init().catch(fail)
