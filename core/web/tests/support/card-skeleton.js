// T-2555..T-2565: the one check of a page's pending cards in a server render (the first paint): every card of the grid
// with its title and a loading state (role="status" with aria-busy, the shared components/ui Loading, or a card's own
// reading skeleton of its final height, or its final-shape facts marked LOADING) in its body, never an empty body. Test support only; never shipped.
import {expect} from 'vitest';

// a status (the shared Loading, a reading skeleton) or a card's own final-shape facts marked LOADING (Options' quotes card)
const LOADING_STATE = /role="status"|data-state="LOADING"/;

/** The grid cards of a server-rendered page: [{id, title, body}] in document order. */
export function gridCards(html) {
  return html.split('<article').slice(1).map((part) => {
    const id = /data-card="([^"]*)"/.exec(part)?.[1] || '';
    const title = (/class="ui-card-title"[^>]*>([\s\S]*?)<\/(?:button|h3)>/.exec(part)?.[1] || '').replace(/<[^>]+>/g, '').replace(/&#x27;/g, "'").replace(/&amp;/g, '&');
    const body = /data-card-body=""[^>]*>([\s\S]*)$/.exec(part.split('</article>')[0])?.[1] || '';
    return {id, title, body};
  });
}

/** Asserts the cards `ids` are drawn (in this order when `ordered`), each with a title and a loading state in its body. */
export function expectPendingCards(html, ids, {ordered = true} = {}) {
  const cards = gridCards(html);
  const drawn = cards.map((c) => c.id);
  if (ordered) expect(drawn).toEqual(ids);
  else expect([...drawn].sort()).toEqual([...ids].sort());
  for (const c of cards) {
    expect(c.title.trim(), `${c.id}: a title`).not.toBe('');
    expect(c.body.replace(/<[^>]+>/g, '').trim() || c.body, `${c.id}: no empty body`).not.toBe('');
    expect(c.body, `${c.id}: a loading state`).toMatch(LOADING_STATE);
  }
  return cards;
}
