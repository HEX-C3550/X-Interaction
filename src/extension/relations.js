// Read only the rendered card's own public tweet fragments.
// Match fragments by Relay object identity, never by order or a nearby tweet.
globalThis.XRelation = function(card) {
  const marker = Object.keys(card).find(k=>k.startsWith('__reactFiber'))
  const tree = marker && card[marker]
  if (!tree) return null
  let ref
  for (let node=tree, n=0; node && n<10; n++,node=node.return) {
    const tweet = node.memoizedProps?.tweet
    if (tweet?.__id && tweet.permalink) {ref=tweet;break}
  }
  if (!ref) return null
  const numbers = new Set(), parents = new Set()
  const valid = id=>typeof id==='string' && /^[1-9]\d{0,21}$/.test(id)
  const link = typeof ref.permalink==='string' && ref.permalink.match(/\/status\/(\d+)(?:\D|$)/)
  if (link) numbers.add(link[1])
  function walk(node,depth) {
    if(!node || depth>40)return
    const t=node.memoizedProps?.tweet
    if(t?.__id===ref.__id) {
      if(valid(t.rest_id))numbers.add(t.rest_id)
      if(valid(t.reply_to_results?.rest_id))parents.add(t.reply_to_results.rest_id)
    }
    for(let child=node.child;child;child=child.sibling)walk(child,depth+1)
  }
  walk(tree,0)
  if(numbers.size!==1 || parents.size!==1)return null
  const id=[...numbers][0], parent=[...parents][0]
  return BigInt(parent)<BigInt(id)?{id,parent}:null
}
