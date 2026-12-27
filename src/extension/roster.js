// Read only the rendered account cards in the primary list of the dedicated tab.
globalThis.readRoster = async function(kind, cached, scroll) {
  const root=document.querySelector('[data-testid=primaryColumn]')||document.querySelector('main,[role=main]')
  if(!root)return {rows:[],moved:false}
  const cards=[...root.querySelectorAll('section ul>li,[data-testid=UserCell]')].filter(e=>
    !e.closest('aside,article,nav,[data-testid=sidebarColumn],[role=complementary],[data-testid=placementTracking]') &&
    !(e.tagName==='LI'&&e.querySelector('[data-testid=UserCell]')))
  const rows=[]
  for(const card of cards){
    const row=XParse.parse(card,{page:kind,owner:'xlocal_owner'})
    if(!row||row.type!==kind)continue
    const handle=row.author_handle
    if(!handle||handle==='xlocal_owner')continue
    const ids=new Set(row.author_id?[row.author_id]:[])
    let promoted=false, name
    function walk(node,depth){
      if(!node||depth>55)return
      const u=node.memoizedProps?.user
      if(u?.promotedMetadata)promoted=true
      if(u?.core?.screen_name?.toLowerCase()===handle){
        if(typeof u.rest_id==='string' && /^[1-9]\d{0,21}$/.test(u.rest_id))ids.add(u.rest_id)
        if(u.core.name)name=u.core.name
      }
      for(let child=node.child;child;child=child.sibling)walk(child,depth+1)
    }
    // Virtualized rows can still point to the placeholder tree after hydration.
    // Both versions must match the visible handle, and ambiguous IDs are skipped.
    const tree=card[Object.keys(card).find(k=>k.startsWith('__reactFiber'))]
    walk(tree,0)
    walk(tree?.alternate,0)
    if(promoted||ids.size!==1)continue
    const id=[...ids][0]
    rows.push({id,handle,name:name||row.display_name,avatar:row.avatar_url})
  }
  await Promise.all(rows.map(async r=>{
    if(!r.avatar || cached[r.id]===r.avatar || !/^https:\/\/pbs\.twimg\.com\/profile_images\/[\w./-]+$/.test(r.avatar))return
    const img=new Image()
    img.crossOrigin='anonymous'
    img.referrerPolicy='no-referrer'
    img.src=r.avatar
    try{
      const ok=await Promise.race([img.decode().then(()=>true),new Promise(resolve=>setTimeout(()=>resolve(false),2500))])
      if(!ok)return
      const canvas=document.createElement('canvas')
      canvas.width=canvas.height=72
      canvas.getContext('2d').drawImage(img,0,0,72,72)
      r.image=canvas.toDataURL('image/webp',0.84)
    }catch{}
  }))
  const before=scrollY
  if(scroll && rows.length)window.scrollBy({top:Math.max(300,innerHeight*.95),behavior:'instant'})
  return {rows,moved:scrollY>before,busy:!!root.querySelector('[role=progressbar]'),cards:cards.length}
}
