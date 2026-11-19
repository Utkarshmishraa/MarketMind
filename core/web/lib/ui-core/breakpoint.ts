// T-1397 (T-1394 section 3.6): which layout breakpoint a screen width uses, and the KPI / grid counts there. Pure ES
// module (no DOM, no fetch, no imports; the Desk loads it as /ui-core/breakpoint.js, wired in B3). `layout` is LAYOUT
// from core/web/lib/ui-layout.js.

// T-2115 live check #25 (a phone held sideways, 800 x 384, kept the desktop layout: 296 px of content beside the rail):
// a landscape screen no taller than bp.phone.landscapeMaxHeight and no wider than landscapeMaxWidth is a phone too (the
// same rule as the CSS phone query); a short desktop window (1366 x 420) keeps the desktop layout.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Layout = {bp: Record<string, any>};
export type Place = {col: number; top: number; w: number; fill?: number; h?: number};
export type GridRules = {cols?: {lightPages?: string[]; light?: unknown; default?: unknown}; spanMax?: Record<string, unknown>; holeMax?: unknown} | null | undefined;
type Elastic = ReadonlyArray<{min?: unknown; max?: unknown} | null | undefined | false>;
type Band = {lo: number; hi: number};

export function breakpointFor(width: number, layout: Layout, height?: number): string {
  const bp = layout.bp;
  if (bp.phone && width <= bp.phone.maxWidth) return 'phone';
  if (bp.phone && bp.phone.landscapeMaxHeight && typeof height === 'number' && height <= bp.phone.landscapeMaxHeight && width > height
    && width <= bp.phone.landscapeMaxWidth) return 'phone';
  const widths = Object.keys(bp).filter(k => /^\d+$/.test(k)).map(Number).sort((a, b) => a - b);
  let key = widths[0];
  for (const w of widths) if (width >= w) key = w;
  return String(key);
}

// T-2163: the one phone media query (portrait up to bp.phone.maxWidth, or a short landscape screen), built from the layout
// so JS matchMedia and the CSS phone blocks use the same rule as breakpointFor (the CSS copies are checked against this
// string by tests/t2163-phone-query.test.js; app/ui-tokens.css is generated with it by scripts/ui_tokens.py).
export function phoneMediaQuery(layout: Layout): string {
  const p = layout.bp.phone;
  return `(max-width: ${p.maxWidth}px), (max-width: ${p.landscapeMaxWidth}px) and (max-height: ${p.landscapeMaxHeight}px) and (orientation: landscape)`;
}

// T-4030 (owner 17 Nov 2026 14:20: 'All pages ui must be dynamic so it can adjust to any screen size need not to
// hardcode at every width'): the ONE column rule of every card grid, from the grid's OWN width, never a table of screen
// widths. A grid `gridWidth` px wide holds one column per `minColW` px (layout.json grid.colMinW) with `gap` between, at
// least one; a phone, a narrow window and a grid beside a side menu get fewer columns from the same rule. The page's
// cap (pageColsCap) is applied by gridColsFor. Null while the width is not known (the CSS flow draws the first paint:
// ui.css .ui-grid[data-grid-flow], the same rule in CSS). Replaces the old breakpoint table (bp.*.cols, gridCols) and
// fitCols (T-1643: no card narrower than the minimum is the same rule).
export function fluidCols(gridWidth: unknown, minColW: unknown, gap: unknown = 0): number | null {
  const w = Number(gridWidth), m = Number(minColW), g = Math.max(0, Number(gap) || 0);
  if (!(w > 0) || !(m > 0)) return null;
  return Math.max(1, Math.floor((w + g) / (m + g)));
}

// T-2507 L (owner 31 Oct, Options at 1900 px: the ladder column ended after ~300 px, the tool column after one card, the
// third ran on, and the next cards sat in a row under the tallest column): the ONE card flow of every page. The browser's
// own grid placement put each card in the first free slot of a row-by-row scan, so a two-column card waited for a row
// where both its columns were free and the cards after it could not go back up, and a second grid stacked under the
// whole first one. Now each card, in the page's (urgency) reading order, goes to the top of the column that ends
// highest (a card `w` columns wide: the run of w columns whose lowest end is highest; ties: the leftmost), so a short
// column always takes the next card and no column ends more than one card short of the others.
// `heights`: each card's height (measured; 0 before the first measure), `wants`: its columns (1 when not given, never
// more than `cols`), `gap`: the space under every card. Returns each card's {col, top, w} (col from 0, top in the same
// unit as the heights) and the columns' ends.
// T-3663 (owner 16 Nov 2026: a big gap under the Research summary card; System, all one-column cards, has none): `rules`
// = layout.json grid ({spanMax, holeMax}). A card never takes more than spanMax[cols] columns (no full-width row in a
// multi-column grid), and a wide card goes only where it starts at most holeMax below the column that ends highest; where
// no run of columns starts that high, it is one column wide at the column that ends highest. Without rules the
// wanted width is kept (up to the grid).
// Owner 16 Nov 2026: 3 card columns per screen, 4 at most where cards hold less detail (layout.json grid.cols). The
// most columns a page's grid draws, by its label; Infinity for a page that keeps the breakpoint's columns (no rules).
export function pageColsCap(label: unknown, rules: GridRules): number {
  const c = rules && rules.cols;
  if (!c) return Infinity;
  const light = (c.lightPages || []).some(page => String(label || '').startsWith(page));
  const cap = Number(light ? c.light : c.default);
  return Number.isFinite(cap) && cap >= 1 ? Math.floor(cap) : Infinity;
}

export function spanLimit(cols: unknown, rules: GridRules): number {
  const c = Math.max(1, Math.floor(Number(cols)) || 1);
  const max = rules && rules.spanMax ? Number(rules.spanMax[String(c)]) : NaN;
  return Number.isFinite(max) && max >= 1 ? Math.min(c, Math.floor(max)) : c;
}

export function placeCards(heights: readonly unknown[] | null | undefined, wants: readonly unknown[] | null | undefined, cols: unknown, gap: unknown = 0,
  rules: GridRules = null): {places: Place[]; ends: number[]} {
  const c = Math.max(1, Math.floor(Number(cols)) || 1);
  const g = Math.max(0, Number(gap) || 0);
  const limit = spanLimit(c, rules);
  const holeMax = rules && Number.isFinite(Number(rules.holeMax)) ? Math.max(0, Number(rules.holeMax)) : Infinity;
  const ends: number[] = new Array(c).fill(0);
  // a run qualifies when it starts at most maxHole below the column that ends highest (so no column, its own or another,
  // is left more than maxHole short above it, the way one-column cards always pack)
  const best = (w: number, maxHole: number): {col: number; top: number} | null => {
    const low = Math.min(...ends);
    let col = -1, top = Infinity;
    for (let start = 0; start + w <= c; start += 1) {
      const at = Math.max(...ends.slice(start, start + w));
      if (at - low <= maxHole && at < top) { top = at; col = start; }
    }
    return col < 0 ? null : {col, top};
  };
  const places = (heights || []).map((raw, i) => {
    const h = Math.max(0, Number(raw) || 0);
    let w = Math.min(limit,Math.max(1, Math.floor(Number((wants || [])[i])) || 1));
    let at = best(w, holeMax);
    if (!at) { w = 1; at = best(1, Infinity) as {col: number; top: number}; }
    for (let k = at.col; k < at.col + w; k += 1) ends[k] = at.top + h + g;
    return {col: at.col, top: at.top, w};
  });
  return {places, ends};
}

// The columns a grid draws = the ones its width holds (fluidCols), capped by the page (pageColsCap). T-3916 (17 Nov 2026: an Ideas detail with
// one card was one full-width card, two cards two half-width cards at 1920): the number of cards never changes the
// columns, so a card is always one column of the page wide (or the columns it asks for, placeCards); a grid with fewer
// cards than columns leaves the rest of its row empty.
export function gridColsFor<C extends number | null | undefined>(breakCols: C, label: unknown, rules: GridRules): C | number {
  if (!breakCols) return breakCols;
  return Math.max(1, Math.min(breakCols, pageColsCap(label, rules)));
}

// UI refinement X1 (owner 16 Nov 2026 review: Home 185 px empty under column 1 above the full-width heatmap at 1366,
// 493 px at 1920; Option chain 205 px; Research about 440 px): after placeCards the columns end ragged, and a full row
// under the grid leaves the short columns' space empty. levelColumns evens them out:
//  1. (move) while the tallest column's last card is one column wide and moving it to the top of the shortest column
//     makes the spread between the highest and the lowest column end smaller, it moves there;
//  2. (fill) the last card of every column gets `fill` = px it is stretched so its column ends where the tallest ends
//     (a wide card only when it is the last card of every column it spans), so the grid ends flush.
//     T-3948 / T-3936 (17 Nov 2026: News "Economy", 4 stories, was 1,906 px tall with 1,470 px empty; the last card of
//     each Ideas and Trades detail column a tall empty box): a card is stretched only when its column is at most
//     `opts.fillMax` (layout.json grid.fillMax) short of the common end; a column further short keeps its last card at
//     its own height and the space under it stays empty (never a mostly empty card). Without fillMax: no limit.
// `places` = placeCards' places (or keepFlow's); `opts.move` false keeps every card in its column (fill only).
// `opts.elastic` (T-4050): per card {min, max} or null, the scroll cards that may grow or shrink so the columns end
// together (stretchColumns, before the fill). Returns {places: [{col, top, w, fill, h}], ends} with `h` = the card's
// height after it and `ends` = the columns' ends after the fill (all equal when every column's
// last card could be stretched). Pure; heights and gap in the same unit.
export function levelColumns(places: ReadonlyArray<{col: number; top: number; w?: number}> | null | undefined, heights: readonly unknown[] | null | undefined,
  cols: unknown, gap: unknown = 0, opts: {move?: boolean; elastic?: Elastic; fillMax?: unknown; moveCost?: unknown; holeMax?: unknown; pinned?: ReadonlySet<number> | null; keep?: ReadonlyArray<number | null | undefined> | null; stayCost?: unknown} = {}): {places: Place[]; ends: number[]} {
  const c = Math.max(1, Math.floor(Number(cols)) || 1);
  const g = Math.max(0, Number(gap) || 0);
  const hs = (heights || []).map(h => Math.max(0, Number(h) || 0));
  const ps: Place[] = (places || []).map(p => ({col: p.col, top: p.top, w: p.w || 1}));
  const bottom = (i: number): number => ps[i].top + hs[i] + g;
  const endsOf = (): number[] => {
    const ends: number[] = new Array(c).fill(0);
    ps.forEach((p, i) => { for (let k = p.col; k < p.col + p.w && k < c; k += 1) ends[k] = Math.max(ends[k], bottom(i)); });
    return ends;
  };
  const spread = (ends: number[]): number => Math.max(...ends) - Math.min(...ends);
  if (opts.move !== false && c > 1) {
    // with scroll cards (opts.elastic) the elastic levelling below does the fitting and the top row keeps the reading order
    const pinned = new Set<number>(opts.pinned || []);
    if (opts.elastic && opts.elastic.some(Boolean)) ps.forEach((p, i) => { if (p.top === 0) pinned.add(i); });
    const moved = balanceColumns(ps, hs, c, g, {moveCost: opts.moveCost, holeMax: opts.holeMax, pinned, keep: opts.keep, stayCost: opts.stayCost});
    moved.forEach((p, i) => { ps[i].col = p.col; ps[i].top = p.top; });
  }
  if (opts.elastic && c > 1 && opts.elastic.some(Boolean)) {
    const best = packElastic(ps, hs, c, g, opts.elastic);
    best.ps.forEach((p, i) => { ps[i].col = p.col; ps[i].top = p.top; });
    best.hs.forEach((h, i) => { hs[i] = h; });
  }
  const ends = endsOf();
  const end = ends.length ? Math.max(...ends) : 0;
  const fillMax = opts.fillMax != null && Number.isFinite(Number(opts.fillMax)) ? Math.max(0, Number(opts.fillMax)) : Infinity;
  ps.forEach((p, i) => {
    let lastEverywhere = true;
    for (let k = p.col; k < p.col + p.w && k < c; k += 1) if (ends[k] !== bottom(i)) lastEverywhere = false;
    const short = end - bottom(i);
    p.fill = lastEverywhere ? Math.min(short, fillMax) : 0;
  });
  const filled = ends.slice();
  ps.forEach((p, i) => { if ((p.fill as number) > 0) for (let k = p.col; k < p.col + p.w && k < c; k += 1) filled[k] = bottom(i) + (p.fill as number); });
  ps.forEach((p, i) => { p.h = hs[i]; });
  return {places: ps, ends: filled};
}

// Owner 19 Nov 2026 ('still many gaps are visible': Option chain 157-167 px under the left and middle columns at 1366 and
// 1673 while the right column's Direction card ran on, Home 1673 x 908 a large empty area under the middle and right
// columns): placeCards puts each card, in reading order, at the top of the column that ends highest, which leaves one
// column far longer than the others whenever a tall card comes late or early. balanceColumns is the best fit by measured
// height: it works from the column each card got and keeps trying (a card to another column, two cards swapped) while
// that makes the columns end closer together, counting the px a wide card leaves empty under it as spread too. Each
// card that leaves its reading-order column costs `moveCost` px (layout.json grid.moveCost), so a card moves only for
// a real gain and a page that already ends together is left exactly as the reading order drew it. Inside a column the
// cards keep the reading order (the owner's order, a dragged card included: `pinned` = the cards the viewer placed
// himself, which never leave their place). A wide card keeps its columns. Pure; returns each card's {col, top}.
export function balanceColumns(places: ReadonlyArray<{col: number; top?: number; w?: number}> | null | undefined, heights: readonly unknown[] | null | undefined,
  cols: unknown, gap: unknown = 0, opts: {moveCost?: unknown; holeMax?: unknown; pinned?: ReadonlySet<number> | null; keep?: ReadonlyArray<number | null | undefined> | null; stayCost?: unknown} = {}): Array<{col: number; top: number}> {
  const c = Math.max(1, Math.floor(Number(cols)) || 1);
  const g = Math.max(0, Number(gap) || 0);
  const hs = (heights || []).map(h => Math.max(0, Number(h) || 0));
  const ws = (places || []).map(p => Math.max(1, p.w || 1));
  const n = ws.length;
  const moveCost = opts.moveCost != null && Number.isFinite(Number(opts.moveCost)) ? Math.max(0, Number(opts.moveCost)) : g;
  const holeMax = opts.holeMax != null && Number.isFinite(Number(opts.holeMax)) ? Math.max(0, Number(opts.holeMax)) : Infinity;
  const start = (places || []).map(p => Math.min(c - 1, Math.max(0, p.col)));
  // the order the cards are stacked in: the reading order, except that a one-column card moved into a column that a LATER
  // wide card covers is stacked under that wide card (so the wide card keeps its place at the top of its columns instead
  // of leaving a hole beside the earlier card)
  const orderOf = (assign: number[]): number[] => {
    const key = assign.map((col, i) => {
      if (ws[i] > 1 || col === start[i]) return i;   // a card in its own place keeps the reading order
      let k = i;
      for (let j = i + 1; j < n; j += 1) if (ws[j] > 1 && start[j] <= col && col < start[j] + ws[j]) k = j + 0.5;
      return k;
    });
    return key.map((_, i) => i).sort((a, b) => key[a] - key[b] || a - b);
  };
  const drawn = (assign: number[]): {col: number; top: number}[] => {
    const ends: number[] = new Array(c).fill(0);
    const out: {col: number; top: number}[] = new Array(n);
    for (const i of orderOf(assign)) {
      const col = ws[i] > 1 ? start[i] : assign[i];
      let top = 0;
      for (let k = col; k < col + ws[i] && k < c; k += 1) top = Math.max(top, ends[k]);
      for (let k = col; k < col + ws[i] && k < c; k += 1) ends[k] = top + hs[i] + g;
      out[i] = {col, top};
    }
    return out;
  };
  const initial = (places || []).map((p, i) => ({col: start[i], top: Number(p.top) || 0}));
  if (c < 2 || n < 2) return initial;
  const base = drawn(start);
  const used = new Set<number>();
  base.forEach((p, i) => { for (let k = p.col; k < p.col + ws[i] && k < c; k += 1) used.add(k); });
  if (used.size < 2) return initial;
  const spreadOf = (at: {col: number; top: number}[]): number => {
    const ends: number[] = new Array(c).fill(0);
    at.forEach((p, i) => { for (let k = p.col; k < p.col + ws[i] && k < c; k += 1) ends[k] = Math.max(ends[k], p.top + hs[i] + g); });
    const e = [...used].map(k => ends[k]);
    return Math.max(...e) - Math.min(...e);
  };
  const spread0 = spreadOf(base);
  // what every move is charged against: the reading order (moveCost a card) or, for a page already drawn, the grouping
  // drawn (stayCost a card; see `keep` below), and the spread no grouping may exceed
  let ref = start, unit = moveCost, cap = spread0;
  const cost = (assign: number[]): number => {
    const at = drawn(assign);
    if (spreadOf(at) > cap + 1e-9) return Infinity;   // the columns never end further apart than the reading order drew them
    const ends: number[] = new Array(c).fill(0);
    let hole = 0;
    for (const i of orderOf(assign)) {
      const p = at[i];
      for (let k = p.col; k < p.col + ws[i] && k < c; k += 1) {
        const empty = p.top - ends[k];
        hole += empty + (ws[i] > 1 && empty > holeMax ? 10 * (empty - holeMax) : 0);   // a wide card never leaves more than holeMax empty under it
        ends[k] = p.top + hs[i] + g;
      }
    }
    let moved = 0;
    // a card of the top row costs four moves: the reading order's first row is the page's lead (act now, watch, info)
    assign.forEach((col, i) => { if (ws[i] === 1 && col !== ref[i]) moved += base[i].top === 0 ? 4 : 1; });
    return spreadOf(at) + hole + moved * unit;
  };
  const free = start.map((_, i) => ws[i] === 1 && !(opts.pinned && opts.pinned.has(i)));
  const ids = free.map((f, i) => (f ? i : -1)).filter(i => i >= 0);
  let cur = start.slice();
  // Owner 19 Nov 2026 ('this section is flickering too hard', News > Insights): the reading order is chaotic (two columns
  // ending a pixel apart swap which one takes the next card), and the moves were charged against it, so a pixel or two
  // of change in one card's measured height (a chip arriving, text rounding, one more line) made the best fit another
  // grouping and a third of the cards jumped columns. `keep` = the column each card has in the layout just drawn: when
  // it still stands (no wider spread than the reading order or itself), the search starts from it and a card leaves its
  // column only for a gain of more than `stayCost` px of spread.
  const stay = opts.stayCost != null && Number.isFinite(Number(opts.stayCost)) ? Math.max(0, Number(opts.stayCost)) : 0;
  if (opts.keep && stay > 0) {
    const keep = opts.keep;
    const kept = start.map((s, i) => { const k = keep[i]; return free[i] && typeof k === 'number' && Number.isInteger(k) && used.has(k) ? k : s; });
    if (kept.some((k, i) => k !== start[i])) {
      ref = kept; unit = stay; cap = Math.max(spread0, spreadOf(drawn(kept)));
      cur = kept;
    }
  }
  let best = cost(cur);   // the start has no moves charged: it is the reading order itself, or the grouping drawn
  const swaps = ids.length <= 40;
  for (let step = 0; step < 80 && best > 0; step += 1) {
    let pick: number[] | null = null, pickCost = best;
    const trial = (next: number[]) => { const v = cost(next); if (v < pickCost - 1e-9) { pickCost = v; pick = next; } };
    for (const i of ids) {
      for (const k of used) {
        if (k === cur[i]) continue;
        const next = cur.slice(); next[i] = k; trial(next);
      }
    }
    if (swaps) {
      for (let a = 0; a < ids.length; a += 1) {
        for (let b = a + 1; b < ids.length; b += 1) {
          if (cur[ids[a]] === cur[ids[b]]) continue;
          const next = cur.slice(); next[ids[a]] = cur[ids[b]]; next[ids[b]] = cur[ids[a]]; trial(next);
        }
      }
    }
    if (!pick) break;
    cur = pick; best = pickCost;
  }
  // the same groups of cards, the columns named so that the group of the earliest card is leftmost (columns are alike
  // in height, so a swap that only renamed them never changes the ends; the reading order runs left to right)
  if (!ws.some(w => w > 1) && !(opts.pinned && opts.pinned.size)) {
    const firsts = [...used].map(k => ({k, first: cur.findIndex(col => col === k)})).filter(x => x.first >= 0).sort((a, b) => a.first - b.first);
    const slots = firsts.map(x => x.k).sort((a, b) => a - b);
    const name = new Map<number, number>(firsts.map((x, i) => [x.k, slots[i]]));
    cur = cur.map(col => name.get(col) ?? col);
  }
  return drawn(cur);
}

// T-4050 (owner 17 Nov 2026, News: a hole on the left the moment you scroll): layout.json grid._bodyMinVh. `elastic[i]`
// = {min, max} for a card marked scroll (null for the others): its height may be anything from min to max. The common
// end is the lowest end every column can reach (at least the highest end a column needs at its least, at most today's
// tallest end); each column's elastic cards, the lowest first, grow or shrink to it and the cards under them follow.
// A column holding a card wider than one column is fixed. Changes `ps` (tops) and `hs` (heights) in place.
// T-4050: the elastic levelling alone cannot fill a column of cards that cannot grow (News at 1920: 'Your trades and
// holdings' alone in the first column, two fixed lists in the second). So it also tries, one move at a time, moving a
// card that is not the top card of its column to the end of another column, and keeps a move only when the columns
// then end closer together (stretchColumns after each try); the top card of every column stays where the reading order
// put it. Returns the best {ps, hs} (copies).
type Packed = {ps: Place[]; hs: number[]; spread: number};
function packElastic(ps0: Place[], hs0: number[], c: number, g: number, elastic: Elastic): Packed {
  const fixed = new Set<number>();
  ps0.forEach(p => { if (p.w > 1) for (let k = p.col; k < p.col + p.w && k < c; k += 1) fixed.add(k); });
  const settle = (places: Place[]): Packed => {
    const ps = places.map(p => ({...p})), hs = hs0.slice();
    for (let k = 0; k < c; k += 1) {   // each column's cards stacked one gap apart from its top card (no gap left by a move)
      if (fixed.has(k)) continue;
      const ids = ps.map((p, i) => i).filter(i => ps[i].col === k).sort((a, b) => ps[a].top - ps[b].top);
      let top = ids.length ? Math.min(ps[ids[0]].top, ...ps0.filter(p => p.col === k).map(p => p.top)) : 0;
      for (const i of ids) { ps[i].top = top; top += hs[i] + g; }
    }
    stretchColumns(ps, hs, c, g, elastic);
    const ends: Array<number | null> = new Array(c).fill(null);
    ps.forEach((p, i) => { for (let k = p.col; k < p.col + p.w && k < c; k += 1) ends[k] = Math.max(ends[k] ?? 0, p.top + hs[i] + g); });
    const used = ends.filter((e): e is number => e !== null);
    return {ps, hs, spread: used.length ? Math.max(...used) - Math.min(...used) : 0};
  };
  let cur = settle(ps0);
  const tops = (places: Place[]): number[] => Array.from({length: c}, (_, k) => Math.min(...places.filter(p => p.col === k).map(p => p.top)));
  for (let step = 0; step < ps0.length && cur.spread > 0; step += 1) {
    const first = tops(cur.ps);
    let best: Packed | null = null;
    cur.ps.forEach((p, i) => {
      if (p.w !== 1 || fixed.has(p.col) || p.top === first[p.col]) return;
      for (let k = 0; k < c; k += 1) {
        if (k === p.col || fixed.has(k) || !Number.isFinite(first[k])) continue;
        const trial = cur.ps.map(q => ({...q}));
        trial[i].col = k; trial[i].top = Number.MAX_SAFE_INTEGER;
        const r = settle(trial);
        if (r.spread < (best ? (best as Packed).spread : cur.spread) - 0.5) best = r;
      }
    });
    if (!best) break;
    cur = best as Packed;
  }
  return cur;
}

function stretchColumns(ps: Place[], hs: number[], c: number, g: number, elastic: Elastic): void {
  const fixed = new Set<number>();
  ps.forEach(p => { if (p.w > 1) for (let k = p.col; k < p.col + p.w && k < c; k += 1) fixed.add(k); });
  const cols: Array<{k: number; ids: number[]; end: number; lo: number; hi: number; band: (i: number) => Band}> = [];
  for (let k = 0; k < c; k += 1) {
    const ids = ps.map((p, i) => i).filter(i => ps[i].col <= k && k < ps[i].col + ps[i].w).sort((a, b) => ps[a].top - ps[b].top);
    if (!ids.length) continue;   // an empty column (fewer cards than columns) is not levelled
    const end = Math.max(...ids.map(i => ps[i].top + hs[i] + g));
    const band = (i: number): Band => {
      const e = elastic[i];
      return fixed.has(k) || !e ? {lo: hs[i], hi: hs[i]}
        : {lo: Math.min(hs[i], Math.max(0, Number(e.min) || 0)), hi: Math.max(hs[i], Number(e.max) || 0)};
    };
    const lo = end + ids.reduce((s, i) => s + band(i).lo - hs[i], 0);
    const hi = end + ids.reduce((s, i) => s + band(i).hi - hs[i], 0);
    cols.push({k, ids, end, lo, hi, band});
  }
  if (cols.length < 2) return;
  const need = Math.max(...cols.map(x => x.lo));
  const reach = Math.min(...cols.map(x => x.hi), Math.max(...cols.map(x => x.end)));
  const target = Math.max(need, reach);
  for (const col of cols) {
    if (fixed.has(col.k)) continue;
    let delta = target - col.end;
    for (const i of col.ids.slice().reverse()) {
      if (!delta) break;
      const {lo, hi} = col.band(i);
      const next = Math.min(hi, Math.max(lo, hs[i] + delta));
      delta -= next - hs[i];
      hs[i] = next;
    }
    let top = ps[col.ids[0]].top;
    for (const i of col.ids) { ps[i].top = top; top += hs[i] + g; }
  }
}

// T-2555 (the shared blocker of T-2555..T-2565: the grid drew no card before it knew the browser width, so no page could
// show its cards' titles and loading skeletons on the first paint): before the width is known the grid draws every card
// in the CSS flow (ui.css .ui-grid[data-grid-flow]: the breakpoint's columns, fitted to the grid by auto-fill like
// fluidCols, rows as tall as their tallest card). flowPlaces reads where that flow drew each card: `boxes` = each card's
// {left, top} inside the grid, `tracks` = the drawn column widths, `gap` = the column gap. Returns {col, top, w} per card
// (placeCards' shape; `wants` as there) and the column count, or null when the tracks are not known.
export function flowPlaces(boxes: ReadonlyArray<{left?: unknown; top?: unknown} | null | undefined> | null | undefined, wants: readonly unknown[] | null | undefined,
  tracks: readonly unknown[] | null | undefined, gap: unknown = 0): {cols: number; places: Place[]} | null {
  const ws = (tracks || []).map(Number);
  if (!ws.length || ws.some(w => !(w >= 0))) return null;
  const g = Math.max(0, Number(gap) || 0);
  const starts: number[] = [];
  ws.forEach((w, i) => starts.push(i ? starts[i - 1] + ws[i - 1] + g : 0));
  const places = (boxes || []).map((box, i) => {
    const left = Number(box?.left) || 0;
    let col = 0;
    starts.forEach((s, k) => { if (Math.abs(s - left) < Math.abs(starts[col] - left)) col = k; });
    const w = Math.min(ws.length - col, Math.max(1, Math.floor(Number((wants || [])[i])) || 1));
    return {col, top: Math.max(0, Math.round(Number(box?.top) || 0)), w};
  });
  return {cols: ws.length, places};
}

// The measured placement keeps the flow's columns (so no card moves when the width arrives) while it is the same grid:
// the same column count and the same cards in the same order. With every card at its flow height it keeps the flow's
// places exactly; once a height changes (its data arrived, a fold) each card stays in its column and sits one gap under
// the card above it there (a wide card under the lowest of its columns), so a card only moves down or up its own
// column, never across. A new column count or card set ends it (placeCards from then on). Returns the places or null.
export function keepFlow(flow: {cols: number; ids: readonly unknown[]; heights: readonly unknown[]; places: Place[]} | null | undefined, cols: number,
  ids: readonly unknown[], heights: readonly unknown[], gap: unknown = 0): Place[] | null {
  if (!flow || flow.cols !== cols || flow.ids.length !== ids.length) return null;
  for (let i = 0; i < ids.length; i += 1) if (flow.ids[i] !== ids[i]) return null;
  if (heights.every((h, i) => flow.heights[i] === h)) return flow.places;
  const g = Math.max(0, Number(gap) || 0);
  const ends: number[] = new Array(cols).fill(0);
  return flow.places.map((p, i) => {
    const top = Math.max(...ends.slice(p.col, p.col + p.w));
    for (let k = p.col; k < p.col + p.w; k += 1) ends[k] = top + Math.max(0, Number(heights[i]) || 0) + g;
    return {col: p.col, top, w: p.w};
  });
}
