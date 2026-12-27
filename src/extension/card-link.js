// Isolated content scripts cannot see the page's rendered Relay fragments.
// A synchronous request returns only two public post IDs on the same card.
(() => {
  const read = globalThis.XRelation
  document.addEventListener('xlocal-card-query', event => {
    const card = event.target
    if (!card.matches?.('article,[role=article],[data-testid=tweet]') ||
        card.closest('aside,nav,[data-testid=DMDrawer],[data-testid=quoteTweet]') ||
        /^\/(messages|chat|i\/chat)(\/|$)/.test(location.pathname)) return
    const pair = read(card)
    if (pair) card.dispatchEvent(new CustomEvent('xlocal-card-result', {detail: pair.id + ':' + pair.parent}))
  }, true)
})()
