// T-1398 (T-1394 sections 3.3 and 5): the Desk's vanilla twin of mia/web/components/ui/CardGrid.tsx and StateLine.tsx,
// on the same shared core (/ui-core/layout-cards.js layoutCards, /ui-core/breakpoint.js gridCols, /ui-core/age.js) and
// the same class names, attributes and text (parity: mia/web/tests/e2e/t1394-ui-parity.spec.ts). LAYOUT.rows equal
// half-height rows fill the grid; at most LAYOUT.maxCards with a "More (n)" card; each card grows down into free cells;
// "more" grows a card one row in place when the cell below is free, else opens the drawer; the title opens the drawer.
// T-1513: the same no-inner-scroll rule (/ui-core/card-scroll.js): a card that cuts content shows "Show details" (drawer).
// Plain browser ES module; P1 wires it into the Desk. Also on window.MMUI.
import {LAYOUT} from '/ui-layout.js';
import {layoutCards} from '/ui-core/layout-cards.js';
import {gridCols} from '/ui-core/breakpoint.js';
import {ageChip} from '/ui-core/age.js';
import {clipCard, isListCard} from '/ui-core/card-scroll.js';
import {h} from '/ui-drawer.js';

const line = (kind, head, reason, lastGood) => h('p', {class: 'ui-state', 'data-kind': kind, role: 'status'},
  head, reason || '', lastGood ? ` · last good ${lastGood}` : null);
/** "Not available: <reason> · last good 12:01" */
export const unavailableState = (reason, lastGood) => line('na', 'Not available: ', reason, lastGood);
/** "STALE: <reason> · last good 12:01" */
export const staleState = (reason, lastGood) => line('stale', 'STALE: ', reason, lastGood);
/** "Nothing yet: <reason>" */
export const emptyLine = (reason) => line('empty', 'Nothing yet: ', reason);
/** A state chip: word + tone. */
export const chip = (word, tone = 'info') => h('span', {class: 'ui-chip', 'data-tone': tone}, word);

const chipNode = (c) => (!c ? null : c.nodeType ? c.cloneNode(true) : typeof c === 'object' && c.word ? chip(c.word, c.tone) : String(c));
const span = (p) => ({'grid-column': `${p.c0 + 1} / span ${p.w}`, 'grid-row': `${p.r0 + 1} / span ${p.h}`});
const content = (x) => (x === undefined || x === null ? null : x.nodeType ? x.cloneNode(true) : String(x));

/** Grow a placed card one row into a free cell below it; null when there is none (the same rule as CardGrid.tsx). */
export function growOneRow(placed, id, rows) {
  const p = placed.find((x) => x.card.id === id);
  if (!p) return null;
  const r = p.r0 + p.h;
  if (r >= rows) return null;
  const busy = placed.some((q) => q !== p && q.r0 <= r && r < q.r0 + q.h && q.c0 < p.c0 + p.w && p.c0 < q.c0 + q.w);
  return busy ? null : placed.map((q) => (q === p ? {...q, h: q.h + 1} : q));
}

function cardView(p, {now, grown, onMore, drawer}) {
  const c = p.card;
  const age = c.asOf !== undefined && now !== null ? ageChip({asOf: c.asOf, now, staleAfterS: c.staleAfterS, closed: c.closed}) : null;
  const state = c.state === 'na' ? 'na' : c.state === 'stale' || (age && age.state === 'stale') ? 'stale' : 'ok';
  const tall = p.h >= 2 || grown;
  const open = () => drawer && drawer.open({id: `card:${c.id}`, title: c.title, state: chipNode(c.chip),
    body: content(c.detail) || [content(c.body), content(c.full), c.footer ? h('p', {class: 'ui-state'}, content(c.footer)) : null]});
  return h('article', {class: 'ui-card', 'data-card': c.id, 'data-state': state, 'data-scroll': isListCard(c.id, LAYOUT) ? 'list' : 'clip', 'data-rows': p.h, 'data-cols': p.w, style: span(p)},
    h('header', {class: 'ui-card-head'},
      h('button', {type: 'button', class: 'ui-card-title', title: age && age.exact ? `Open the details · ${age.exact}` : 'Open the details', onClick: open}, c.title),
      // drawn only when it has something (as CardGrid.tsx): a chip that arrives later is inserted, never shifts a box
      c.chip || (age && age.chip) || c.full ? h('span', {class: 'ui-card-right'},
        chipNode(c.chip),
        age && age.chip ? h('span', {class: 'ui-age', 'data-state': age.state, 'data-tone': age.tone}, age.chip) : null,
        c.full && !tall ? h('button', {type: 'button', class: 'ui-btn', 'data-card-more': true, onClick: () => onMore(c.id)}, 'more') : null,
        c.full && grown ? h('button', {type: 'button', class: 'ui-btn', 'data-card-more': true, onClick: () => onMore(c.id)}, 'less') : null) : null),
    h('div', {class: 'ui-card-body', 'data-card-body': ''},
      state === 'na' ? unavailableState(c.reason || 'no answer from its source', c.lastGood) : [content(c.body), tall && c.full ? content(c.full) : null]),
    c.footer ? h('footer', {class: 'ui-card-foot'}, content(c.footer)) : null);
}

function moreCard(p, drawer) {
  const rest = p.card.cards;
  return h('button', {type: 'button', class: 'ui-card ui-card-more', 'data-card': 'more', 'data-more-count': rest.length, style: span(p),
    onClick: () => drawer && drawer.open({id: 'card:more', title: p.card.title, body: rest.map((c) => h('section', {'data-more-item': c.id},
      h('h3', {class: 'ui-card-title'}, c.title), c.state === 'na' ? unavailableState(c.reason || '', c.lastGood) : [content(c.body), content(c.full)]))})},
  h('span', {class: 'ui-card-more-title'}, p.card.title),
  h('span', {class: 'ui-card-more-list'}, rest.map((c) => c.title).join(' · ')));
}

/**
 * Render the grid into `el` (it becomes div.ui-grid). cards: [{id, title, body, full, footer, chip, asOf, staleAfterS,
 * closed, w, h, nogrow, state, reason, lastGood, detail}] with body / full / footer as text or nodes. Returns
 * {update(cards, now)}. Columns follow the screen width (gridCols), re-read on resize.
 */
export function renderCardGrid(el, cards, {hasList = false, now = Date.now(), drawer = null, label = 'Cards', win = window} = {}) {
  let list = [], at = now, grown = null, base = [];
  el.className = 'ui-grid';
  el.setAttribute('role', 'region');
  el.setAttribute('aria-label', label);
  el.setAttribute('data-grid-rows', String(LAYOUT.rows));
  const onMore = (id) => {
    if (grown === id) { grown = null; paint(false); return; }
    if (growOneRow(base, id, LAYOUT.rows)) { grown = id; paint(false); return; }
    const c = list.find((x) => x.id === id);
    if (c && drawer) drawer.open({id: `card:${c.id}`, title: c.title, state: chipNode(c.chip), body: content(c.detail) || [content(c.body), content(c.full)]});
  };
  const paint = (relayout = true) => {
    const cols = gridCols(win.innerWidth, hasList, LAYOUT);
    if (relayout) base = layoutCards(list.map((c) => ({...c, w: c.w || 1, h: c.h || 1})), cols, LAYOUT);
    const placed = grown ? growOneRow(base, grown, LAYOUT.rows) || base : base;
    el.setAttribute('data-grid-cols', String(cols));
    el.style.setProperty('--cols', String(cols));
    el.replaceChildren(...placed.map((p) => (p.card.more ? moreCard(p, drawer) : cardView(p, {now: at, grown: grown === p.card.id, onMore, drawer}))));
    clip(placed);
  };
  // T-1513 (as CardGrid.tsx): content cut by the card's slot is one click away in the drawer ("more" already offers it)
  const clip = (placed) => {
    for (const p of placed) {
      const c = p.card;
      const node = c.more ? null : el.querySelector(`:scope > [data-card="${CSS.escape(c.id)}"]`);
      if (!node) continue;
      const list = isListCard(c.id, LAYOUT);
      const tall = p.h >= 2 || grown === c.id;
      if (!clipCard(node, list, win) || list || (c.full && !tall)) continue;
      node.setAttribute('data-clipped', 'true');
      let right = node.querySelector('.ui-card-right');
      if (!right) { right = h('span', {class: 'ui-card-right'}); node.querySelector('.ui-card-head').appendChild(right); }
      const title = node.querySelector('.ui-card-title');
      right.appendChild(h('button', {type: 'button', class: 'ui-btn', 'data-card-details': '', title: 'Show details: the whole card in the drawer',
        'aria-label': `Show details of ${c.title}`, onClick: () => title.click()}, 'more'));
    }
  };
  win.addEventListener('resize', () => paint(true));
  const api = {element: el, update(next, nextNow = Date.now()) { list = next || []; at = nextNow; grown = null; paint(true); }};
  api.update(cards, now);
  return api;
}

if (typeof window !== 'undefined') {
  window.MMUI = Object.assign(window.MMUI || {}, {renderCardGrid, growOneRow, unavailableState, staleState, emptyLine, chip});
}
