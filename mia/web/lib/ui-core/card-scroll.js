// T-1513 RECURRING (owner 23 Oct 2026 22:25: "no scroll rule on cards is still not followed"): the ONE no-inner-scroll
// rule for web and Desk. A collapsed card never shows a scrollbar. When its content is larger than the space the grid can
// give, the card shows its top facts and the rest is one click away ("Show details": the drawer on the web, the card
// opened in place on the Desk). Only the cards declared as lists in mia/config/ui/layout.json `listCards.ids` (a long
// table or list that is the card's whole purpose) may scroll inside. Components never opt out by CSS: a scrolling box a
// component puts inside a collapsed card (overflow auto / scroll) is marked here and lib/ui-core/ui.css clips it.
// Plain ES module like layout-cards.js (no imports, no global DOM access): the web CardGrid and the Desk (desk-v2.js
// layoutFacts, ui-grid.js) call it with their card elements; the Desk loads it as /ui-core/card-scroll.js.

/** True when the config declares this card (its data-card id / the Desk card key) as a list that may scroll. */
export function isListCard(id, layout) {
  const ids = layout && layout.listCards && Array.isArray(layout.listCards.ids) ? layout.listCards.ids : [];
  return ids.includes(id);
}

const SCROLLS = /^(auto|scroll)$/;
const over = (el) => el.scrollHeight > el.clientHeight + 1;

/**
 * Apply the rule to one rendered card. `scrolls` = the card may scroll (a declared list, or a Desk card the trader opened):
 * the marks are removed. Otherwise the card is `data-scroll="clip"`, every box inside it that would scroll vertically is
 * marked `data-noscroll` (ui.css clips it) and the result says whether any content is cut, so the grid shows "Show details".
 * `win` = the window the card lives in (getComputedStyle; the Desk runs in a frame). Returns true when content is hidden.
 */
export function clipCard(card, scrolls, win) {
  if (!card) return false;
  const marked = card.querySelectorAll('[data-noscroll]');
  if (scrolls) {
    card.setAttribute('data-scroll', 'list');
    card.removeAttribute('data-noscroll');
    for (const el of marked) el.removeAttribute('data-noscroll');
    return false;
  }
  card.setAttribute('data-scroll', 'clip');
  const w = win || (card.ownerDocument && card.ownerDocument.defaultView);
  let hidden = false;
  // the card and the boxes whose content is taller than they are; only those can show a vertical scrollbar
  for (const el of [card, ...card.querySelectorAll('*')]) {
    if (!over(el)) continue;
    if (el.hasAttribute('data-noscroll')) { hidden = true; continue; }
    const oy = w ? w.getComputedStyle(el).overflowY : '';
    if (SCROLLS.test(oy)) { el.setAttribute('data-noscroll', ''); hidden = true; }
    else if (oy === 'hidden' || oy === 'clip') {
      // the grid's own clipped boxes (the card, its body): cut content means "Show details"; a one-line ellipsis box is not
      if (el === card || el.hasAttribute('data-card-body')) hidden = true;
    }
  }
  return hidden;
}
