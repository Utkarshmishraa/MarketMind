// T-1397 (T-1394 section 3.3): the ONE card-grid packing rule for web and Desk. Pure ES module: no DOM, no fetch, no
// imports, so React imports it and the Desk loads the same file as a static module (planned URL, wired in B3:
// /ui-core/layout-cards.js on :8001, served from mia/web/lib/ui-core/). Layout numbers come from mia/web/lib/ui-layout.js.
//
// layoutCards(cards, cols, layout) places cards in a grid of `cols` columns x `layout.rows` equal half-height rows:
//   - reading order, first fit; a card is {id, w = columns (default 1), h = rows it needs (default 1), nogrow};
//     a card that needs more rows than are free still gets one row when that fits (it scrolls inside);
//   - at most `layout.maxCards` slots; when cards are left over, the last slot is a "More (n)" card listing them;
//   - then every card (not More, not nogrow) grows down into free cells below it, so no slot stays blank.
// Returns [{card, r0, c0, w, h}] in placement order (r0 / c0 zero-based). Input cards are never changed.

export function layoutCards(cards, cols, layout) {
  const R = Math.max(0, layout.rows | 0);
  const C = Math.max(0, cols | 0);
  const max = Math.max(0, layout.maxCards | 0);
  if (!R || !C || !max || !Array.isArray(cards) || !cards.length) return [];
  const placed = [];
  const more = [];
  const occupied = () => {
    const o = Array.from({length: R}, () => Array(C).fill(false));
    for (const p of placed) for (let r = p.r0; r < p.r0 + p.h; r++) for (let c = p.c0; c < p.c0 + p.w; c++) o[r][c] = true;
    return o;
  };
  const find = (w, h) => {
    const o = occupied();
    for (let r = 0; r + h <= R; r++) {
      for (let c = 0; c + w <= C; c++) {
        let free = true;
        for (let i = r; i < r + h && free; i++) for (let j = c; j < c + w; j++) if (o[i][j]) { free = false; break; }
        if (free) return {r0: r, c0: c, w, h};
      }
    }
    return null;
  };
  for (const card of cards) {
    if (placed.length >= max) { more.push(card); continue; }
    const w = Math.min(Math.max(1, card.w | 0), C);
    const h = Math.min(Math.max(1, card.h | 0), R);
    const slot = find(w, h) || (h > 1 ? find(w, 1) : null);
    if (slot) placed.push({card, ...slot}); else more.push(card);
  }
  if (more.length) {
    // the More card needs one slot inside the max: give back the last placed cards until one is free
    while (placed.length >= max) more.unshift(placed.pop().card);
    let slot = find(1, 1);
    while (!slot && placed.length) { more.unshift(placed.pop().card); slot = find(1, 1); }
    placed.push({card: {id: 'more', more: true, title: `More (${more.length})`, cards: more.slice()}, ...slot});
  }
  let grew = true;
  while (grew) {
    grew = false;
    const o = occupied();
    for (const p of placed) {
      if (p.card.more || p.card.nogrow) continue;
      const r = p.r0 + p.h;
      if (r >= R) continue;
      let free = true;
      for (let c = p.c0; c < p.c0 + p.w; c++) if (o[r][c]) free = false;
      if (free) { p.h += 1; grew = true; break; }
    }
  }
  return placed;
}
