// Calendar comparisons use the existing directed evidence. Never assign an undated like to a month.
function previousMonth(month) {
  const d = new Date(month+'-01T00:00:00Z')
  d.setUTCMonth(d.getUTCMonth()-1)
  return d.toISOString().slice(0,7)
}

function summarizeMonths(events, users, month, query, group, fans) {
  const previous = previousMonth(month)
  const monthly = new Map(), people = new Map(), evidence = new Map(), undated = []
  const q = query.toLowerCase().replace(/^@/,'')
  for (const e of events) {
    const u = users[e.k] || {}
    if (fans && !u.fan || group && u.label !== group) continue
    if (q && ![e.k,u.handle,u.name,u.id].some(x=>x && x.toLowerCase().includes(q))) continue
    if (!e.at) {undated.push(e); continue}
    const m = e.at.slice(0,7)
    monthly.set(m,(monthly.get(m)||0)+1)
    if (m!==month && m!==previous) continue
    if (!people.has(e.k)) {
      people.set(e.k,{k:e.k,name:u.name,id:u.id,month,previous,total:0,prior:0,sent:0,received:0,given:0,earned:0,priorSent:0,priorReceived:0,days:new Set()})
      evidence.set(e.k,[])
    }
    const row = people.get(e.k)
    evidence.get(e.k).push(e)
    if (m===previous) {
      row.prior++
      if (e.action==='sent') row.priorSent++
      else if (['onRoot','onComment','onUnknown'].includes(e.action)) row.priorReceived++
      continue
    }
    row.total++
    row.days.add(e.at.slice(0,10))
    if (e.action==='sent') row.sent++
    else if (['onRoot','onComment','onUnknown'].includes(e.action)) row.received++
    else if (e.action==='given') row.given++
    else row.earned++
  }
  const direction = (sent,received,total)=>sent && received?'双向回复':sent?'我回复':received?'对方回复我':total?'仅点赞':'未观察到'
  for(const row of people.values()){
    row.days = row.days.size
    row.delta = row.total-row.prior
    row.change = !row.prior?'本月有记录':!row.total?'本月未观察到':row.delta>0?'增加':row.delta<0?'减少':'持平'
    row.direction = direction(row.sent,row.received,row.total)
    row.priorDirection = direction(row.priorSent,row.priorReceived,row.prior)
  }
  return {monthly, previous, evidence, undated, rows:[...people.values()]}
}

let monthCache
async function monthlyTable(p) {
  const revision = statusData.revision
  if (!monthCache || monthCache.revision!==revision) {
    const data = await api('table?view=events&limit=0')
    monthCache = {revision,data}
  }
  const {users,rows:events} = monthCache.data
  const month = $('#month').value || new Date().toISOString().slice(0,7)
  const summary = summarizeMonths(events,users,month,p.get('q'),p.get('group'),p.get('fan')==='true')
  const key = p.get('sort')||'total'
  const sign = p.get('desc')==='true'?-1:1
  const all = summary.rows.sort((a,b)=>sign*((a[key]>b[key])-(a[key]<b[key])) || b.prior-a.prior || a.k.localeCompare(b.k))
  const index = Number(p.get('offset')), limit = Number(p.get('limit'))
  return {...summary,month,users,total:all.length,rows:limit?all.slice(index,index+limit):all}
}

function monthChart(d) {
  const months = [d.month]
  while(months.length<12) months.unshift(previousMonth(months[0]))
  const max = Math.max(1,...months.map(m=>d.monthly.get(m)||0))
  const bars = months.map(m=>{
    const n = d.monthly.get(m)||0
    return '<button data-op="monthPick" data-val="'+esc(m)+'" title="'+esc(m)+'"><strong>'+n+'</strong><span style="height:'+Math.max(1,n/max*84)+'px"></span>'+esc(m)+'</button>'
  }).join('')
  const total=d.monthly.get(d.month)||0, prior=d.monthly.get(d.previous)||0
  return panel('<h2>'+esc(d.month)+' · '+total+' 次　'+esc(d.previous)+' · '+prior+' 次　环比 '+(total>prior?'+':'')+(total-prior)+'</h2><div class="months">'+bars+'</div><p>点击月份切换。按 UTC 自然月统计，当前月仅累计至今。0 表示未观察到，记录量也受采集覆盖影响。关系冲突记录已排除。</p>'+
    btn('undated','时间未知 · '+d.undated.length+' 条（全历史，未计入环比）'))
}

function monthDetail(events,title) {
  $('#detail').innerHTML='<h2>'+esc(title)+'</h2>'+table([...events].sort((a,b)=>(b.at||'').localeCompare(a.at||'')),fields.events.split(' '),true)
  $('dialog').showModal()
}
