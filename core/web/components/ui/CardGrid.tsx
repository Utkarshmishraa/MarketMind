'use client';
// T-1398 (T-1394 section 3.3) / T-2115 (owner 28-29 Oct 2026, docs/reviews/2026-10-28-ui-rethink.md B6): the card grid of
// every template page. T-4030: the columns are the ones the grid's own width holds at layout.json grid.colMinW each
// (lib/ui-core/breakpoint fluidCols), capped by the page (pageColsCap), never a table of screen widths.
// Cards are exactly as tall as their content: the grid is a masonry of one-pixel rows (ui.css .ui-grid) and each card
// spans the rows of its own measured height plus the shared gap, so nothing stretches a card to its neighbour's height
// and cards stack under each other with the one gap. The page's reading order fills the columns top first.
// T-2114: every card folds (its head's fold button, remembered per viewer); folded it shows its count and newest time.
// T-2115: on a wide screen (2+ columns) the viewer reorders cards by dragging the grip in a card's head, or with the
// arrow keys on the grip; the order is saved per viewer and grid, and "Reset card order" puts the page's order back.
// "more" shows a card's extra detail in place; the title opens the drawer. Presentation only.
import {useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode} from 'react';
import {LAYOUT} from '@/lib/ui-layout.js';
import {flowPlaces, fluidCols, gridColsFor, keepFlow, levelColumns, pageColsCap, placeCards} from '@/lib/ui-core/breakpoint';
import {ageChip} from '@/lib/ui-core/age.js';
import {applyOrder, foldSummary, moveBy, moveTo, placedByViewer} from '@/lib/ui-core/viewer-prefs';
import {useDrawer} from './Drawer';
import {useAgeNow} from './use-now';
import {UnavailableState} from './StateLine';
import {useSavedOrder} from './use-viewer-prefs';
import {URGENCY_WORDS} from '@/lib/ui-core/urgency-words';   // T-2875: the one urgency word set
import {usePageHelpLines} from './use-page-help';
import {offMarketMode} from '@/lib/ui-core/session-mode';
import {EmptySessionContext} from './EmptyState';
import ProvenanceChip from './ProvenanceChip';
import {provenanceChip} from '@/lib/ui-core/provenance.js';

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

export interface GridCard {
  id: string;
  title: string;
  body?: ReactNode;
  /** extra detail shown in place on "more" (and in the drawer) */
  full?: ReactNode;
  footer?: ReactNode;
  /** a chip shown right of the title (state word); the age chip is drawn from asOf */
  chip?: ReactNode;
  /** the page's shared urgency level for reading order and its cue */
  urgency?: 'act' | 'watch' | 'info';
  /** owner 6 Nov 2026 ('Act now but shows nothing'): the card keeps its level's place, but has nothing to act on or
   *  watch right now, so it shows no urgency word */
  calm?: boolean;
  asOf?: string | number | null;
  staleAfterS?: number;
  closed?: boolean;
  /** columns it needs (a wide chart or heatmap: 2); its height is always its content's */
  w?: number;
  /** items the card lists, shown while it is folded (T-2114) */
  count?: number | null;
  /** 'na' = not available (reason + lastGood), 'stale' forced; otherwise from the age */
  state?: 'ok' | 'stale' | 'na';
  reason?: string;
  lastGood?: string;
  /** drawer body (full detail, basis, history); defaults to body + full */
  detail?: ReactNode;
  /** T-2642 Part 8: where the card's numbers come from, one label of lib/ui-core/provenance.js (provenanceLabel) */
  provenance?: string | null;
  /** owner 4 Nov 2026 ("what are these cards, how do they work"): one plain line, what the card is and how it works.
   *  Owner 10 Nov 2026 (too many "?"): no "?" on the card; the line is in the page's "About this page" card guide
   *  (lib/ui-core/page-help.ts) and at the top of the card's drawer. Never on the face (T-2532). */
  help?: string;
  /** UI refinement X3: an unbounded list (log lines, news, a long table) scrolls inside the card at
   *  layout.json grid.bodyMaxVh; every other card grows with its content */
  scroll?: boolean;
  /** UI refinement X20: the card has nothing to show yet; the grid gathers it into one "Nothing yet" line after the
   *  cards (its title names it) instead of a grid slot */
  empty?: boolean;
  /** the page frame's order (lib/ui-core/page-frame.ts rankCards): a lead card (the trader's own open trades) stays first */
  lead?: boolean;
}

/** T-2642 Part 8: the card's one plain provenance line, in its drawer; the card face shows the short chip in its head
 *  (UI refinement X16: ProvenanceChip). RR6: the line says the chip's word ("Modelled"), never the all-caps label,
 *  which is its tooltip. */
export const ProvenanceLine = ({label}: {label?: string | null}) => {
  if (!label) return null;
  const chip = (provenanceChip as (raw: string, ctx: string) => {word: string; title: string})(label, 'backtest');
  return <p className="ui-provenance" data-provenance={label} title={chip.title}>{chip.word}</p>;
};

const widthStore = {
  subscribe(listener: () => void) { window.addEventListener('resize', listener); return () => window.removeEventListener('resize', listener); },
  // width and height (T-2115 #25: a landscape phone is a phone), one string so the snapshot is stable
  get: () => `${window.innerWidth}x${window.innerHeight}`,
  server: () => null,
};

/** T-4030: the columns a grid as wide as the page would hold at this window width (fluidCols on the window's width less
 *  the page padding; null before mount). Only for a page that lays out its own block beside the grid (Home's index
 *  block); a CardGrid measures its own width (useFluidCols). */
export function useGridCols(): number | null {
  const size = useSyncExternalStore(widthStore.subscribe, widthStore.get, widthStore.server);
  if (size === null) return null;
  return fluidCols(Number(size.split('x')[0]) - 2 * LAYOUT.pad, LAYOUT.grid.colMinW, LAYOUT.gap);
}

/**
 * T-4030: the columns this grid draws, from its OWN width (fluidCols: one per layout.json grid.colMinW px), capped by
 * the page (gridColsFor). Read before the first paint and on every resize of the grid; null until the width is known.
 */
/** T-4030 follow-up (gate 17 Nov 2026: a test renderer's grid node has no getBoundingClientRect and the measuring threw
 *  from a mount effect): a node the grid can measure (a laid-out element in a browser). One that cannot be measured
 *  keeps the CSS flow (ui.css .ui-grid[data-grid-flow]): no column count, no placement, never an error. */
export const canMeasure = (el: unknown): el is HTMLElement => Boolean(el) && typeof getComputedStyle === 'function'
  && typeof (el as HTMLElement).getBoundingClientRect === 'function' && typeof (el as HTMLElement).querySelectorAll === 'function';
const rectOf = (el: Element) => (typeof el.getBoundingClientRect === 'function' ? el.getBoundingClientRect() : {left: 0, top: 0, height: 0});

function useFluidCols(gridRef: React.RefObject<HTMLDivElement | null>, label: string): number | null {
  const [fit, setFit] = useState<{w: number; gap: number} | null>(null);
  useIsoLayoutEffect(() => {
    const grid = gridRef.current;
    if (!canMeasure(grid)) return undefined;
    const read = () => {
      const next = {w: grid.clientWidth, gap: parseFloat(getComputedStyle(grid).columnGap) || LAYOUT.gap};
      setFit((prev) => (prev && prev.w === next.w && prev.gap === next.gap ? prev : next));
    };
    read();
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(read) : null;
    ro?.observe(grid);
    return () => ro?.disconnect();
  }, [gridRef]);
  return fit ? gridColsFor(fluidCols(fit.w, LAYOUT.grid.colMinW, fit.gap), label, LAYOUT.grid) : null;
}

/**
 * T-2115 / T-2507 L: the one card flow. Every card's height is measured before the first paint and again whenever a
 * card's size changes (data arriving, a fold, "more"); breakpoint placeCards then puts each card, in reading order, at
 * the top of the column that ends highest, and the card is pinned there on the one-pixel grid rows (its column and its
 * first row, spanning its height plus the gap). So a short column always takes the next card (no hole under it).
 * Writes straight to the cards' style, so a measure never re-renders the page.
 */
/** T-3663 (owner 16 Nov 2026): a card layout.json grid.fullRow names (the Option chain's charts, the Home heatmap) is
 *  never a grid card: it is drawn after the grid in the full-width rows (FullRowCard), always shown, no fold, no popup.
 *  Every other card asks for its own columns, capped by the packing rule. */
export const isFullRow = (id: string) => (LAYOUT.grid.fullRow as readonly string[]).includes(id);
const wantOf = (el: HTMLElement): number => Number(el.dataset.cols) || 1;
/** T-4050: a scroll card's whole list (its body's content, however tall the body is drawn) and the rest of the card (head,
 *  foot, border), so an elastic card's own size never feeds back into what it measures. */
function listParts(el: HTMLElement): {list: number; rest: number} | null {
  const body = el.querySelector<HTMLElement>(':scope > [data-card-body]');
  if (!body) return null;
  const box = rectOf(body);
  const bottom = Array.from(body.children).reduce((m, k) => { const r = rectOf(k); return Math.max(m, r.top + r.height - box.top + body.scrollTop); }, 0);
  const rest = Array.from(el.children).reduce((s, k) => (k === body ? s : s + rectOf(k).height), 0) + (el.offsetHeight - el.clientHeight);
  return {list: Math.ceil(bottom + (parseFloat(getComputedStyle(body).paddingBottom) || 0)), rest: Math.ceil(rest)};
}

/** T-3948 reopened (live 19 Nov 2026: with a search on News the cards stayed as tall as before the search: Companies
 *  760 px with 632 px empty; watch 232 px for one 90 px line): an elastic scroll card has a height in pixels set by the
 *  levelling, so the card's own box never changes when its list does and the observer of the card's size never fired:
 *  the grid was not placed again after a search, a filter or a new answer. The lists themselves are watched: each
 *  child of the body of every scroll card and of every card that still carries a set height. A list that is replaced
 *  (rows by an empty line) reports its removal, the grid is placed again and the new child is watched from then on. */
export function watchLists(ro: {observe: (el: Element) => void; unobserve: (el: Element) => void}, cards: ReadonlyArray<HTMLElement>, watched: Set<Element>): void {
  const now = new Set<Element>();
  for (const el of cards) {
    if (!el.hasAttribute('data-scroll') && !el.style.height) continue;
    const body = el.querySelector(':scope > [data-card-body]');
    for (const kid of Array.from(body?.children || [])) now.add(kid);
  }
  for (const kid of [...watched]) if (!now.has(kid)) { ro.unobserve(kid); watched.delete(kid); }
  for (const kid of now) if (!watched.has(kid)) { ro.observe(kid); watched.add(kid); }
}

interface Flow { cols: number; ids: string[]; heights: number[]; places: {col: number; top: number; w: number}[] }

function useMasonry(gridRef: React.RefObject<HTMLDivElement | null>, cols: number | null, sig: string, placed: string) {
  // T-2555: where the CSS flow drew the cards before the width was known; the first placement keeps it (keepFlow)
  const flow = useRef<Flow | null>(null);
  // owner 19 Nov 2026 ('this section is flickering too hard'): the column each card has now, so a small change in one
  // card's height does not regroup the page (balanceColumns opts.keep / layout.json grid.stayCost)
  const drawn = useRef<{cols: number; at: Map<string, number>} | null>(null);
  useIsoLayoutEffect(() => {
    const grid = gridRef.current;
    if (!canMeasure(grid)) return undefined;   // the CSS flow draws the cards
    const cards = () => Array.from(grid.querySelectorAll<HTMLElement>(':scope > [data-card]'));
    // UI refinement X1: a card's own height (its head, body and foot), never the stretch levelColumns gave it
    const heightsOf = (els: HTMLElement[]) => els.map((el) => (el.style.minHeight
      ? Math.ceil(Array.from(el.children).reduce((s, k) => s + rectOf(k).height, 0) + (el.offsetHeight - el.clientHeight))
      : Math.ceil(rectOf(el).height)));
    if (!cols) {
      const cs = getComputedStyle(grid);
      const els = cards();
      const box = grid.getBoundingClientRect();
      const read = flowPlaces(els.map((el) => { const r = rectOf(el); return {left: r.left - box.left - grid.clientLeft, top: r.top - box.top - grid.clientTop}; }),
        els.map((el) => Number(el.dataset.cols) || 1), String(cs.gridTemplateColumns || '').trim().split(/\s+/).filter(Boolean).map(parseFloat),
        parseFloat(cs.columnGap) || LAYOUT.gap);
      flow.current = read ? {cols: read.cols, ids: els.map((el) => el.dataset.card || ''), heights: heightsOf(els), places: read.places} : null;
      return undefined;
    }
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(() => place()) : null;
    const watched = new Set<Element>();
    const place = () => {
      const gap = parseFloat(getComputedStyle(grid).columnGap) || LAYOUT.gap;
      const els = cards();
      // T-4050 (layout.json grid._bodyMinVh): outside the phone (its body bound is not 'none') a scroll card is elastic:
      // from its head and foot plus bodyMinVh of the window (or its whole list) up to its whole list; until the levelling
      // says otherwise it is as tall as its list at bodyMaxVh
      const bounded = cols > 1 && getComputedStyle(grid).getPropertyValue('--card-body-max').trim() !== 'none';
      const vh = (pct: number) => (window.innerHeight * pct) / 100;
      const parts = els.map((el) => (bounded && el.hasAttribute('data-scroll') ? listParts(el) : null));
      const elastic = parts.map((p) => (p ? {min: p.rest + Math.min(p.list, vh(LAYOUT.grid.bodyMinVh)), max: p.rest + p.list} : null));
      const heights = heightsOf(els).map((h, i) => { const p = parts[i]; return p ? Math.ceil(p.rest + Math.min(p.list, vh(LAYOUT.grid.bodyMaxVh))) : h; });
      // T-3663: the one packing rule (layout.json grid: no full-width row, no hole under a wide card); the CSS flow's
      // places are kept only while they draw every card at the width the rule gives it
      const planned: Flow['places'] = placeCards(heights, els.map(wantOf), cols, gap, LAYOUT.grid).places;
      let kept: Flow['places'] | null = keepFlow(flow.current, cols, els.map((el) => el.dataset.card || ''), heights, gap);
      if (kept && kept.some((p: Flow['places'][number], i: number) => p.w !== planned[i].w)) kept = null;
      if (!kept) flow.current = null;   // a new column count or card set: the one flow from now on
      // UI refinement X1: the columns levelled and every column's last card stretched to the common end (no hole above
      // a full row); a kept CSS flow keeps every card in its column (fill only). T-3948: a card is stretched by at most
      // layout.json grid.fillMax, never into a mostly empty box
      // owner 19 Nov 2026 (T-4229): the best fit by measured height (balanceColumns); a card the viewer dragged stays put
      const pinned = new Set<number>();
      (JSON.parse(placed) as string[]).forEach((id) => { const at = els.findIndex((el) => el.dataset.card === id); if (at >= 0) pinned.add(at); });
      const ids = els.map((el) => el.dataset.card || '');
      const keep = drawn.current && drawn.current.cols === cols ? ids.map((id) => drawn.current?.at.get(id)) : null;
      const places = levelColumns(kept || planned, heights, cols, gap, {move: !kept, fillMax: LAYOUT.grid.fillMax, elastic,
        moveCost: LAYOUT.grid.moveCost, holeMax: LAYOUT.grid.holeMax, pinned, keep, stayCost: LAYOUT.grid.stayCost}).places;
      drawn.current = {cols, at: new Map(ids.map((id, i) => [id, places[i].col]))};
      els.forEach((el, i) => {
        const p = places[i];
        const h = Math.ceil(p.h ?? heights[i]);
        const fill = Math.max(0, Math.round(p.fill || 0));
        const column = `${p.col + 1} / span ${p.w}`;
        const row = `${Math.round(p.top) + 1} / span ${Math.max(1, Math.ceil(h + gap) + fill)}`;
        const minHeight = fill ? `${h + fill}px` : '';
        const height = elastic[i] ? `${h}px` : '';
        if (el.style.gridColumn !== column) el.style.gridColumn = column;
        if (el.style.gridRow !== row) el.style.gridRow = row;
        if (el.style.minHeight !== minHeight) el.style.minHeight = minHeight;
        if (el.style.height !== height) el.style.height = height;
        if (elastic[i]) el.dataset.elastic = ''; else delete el.dataset.elastic;
        if (el.dataset.span !== String(p.w)) el.dataset.span = String(p.w);
        const filled = fill ? 'true' : '';
        if ((el.dataset.fill || '') !== filled) { if (filled) el.dataset.fill = filled; else delete el.dataset.fill; }
      });
      if (ro) watchLists(ro, els, watched);   // T-3948: a card with a set height reports nothing itself when its list changes
    };
    place();
    if (!ro) return undefined;
    cards().forEach((el) => ro.observe(el));
    return () => ro.disconnect();
  }, [gridRef, cols, sig]);
}

// T-1607: a card's drawer shows the card as it is NOW. The drawer keeps the body it was opened with, so a body built from
// the card at the click froze there. The grid publishes its current cards to a small store; the drawer body reads the
// card by id from it.
interface CardStore { get: () => GridCard[]; subscribe: (fn: () => void) => () => void; set: (cards: GridCard[]) => void }
function createCardStore(cards: GridCard[]): CardStore {
  let cur = cards;
  const subs = new Set<() => void>();
  return {get: () => cur, subscribe: (fn) => { subs.add(fn); return () => { subs.delete(fn); }; },
    set: (next) => { if (next !== cur) { cur = next; subs.forEach((fn) => fn()); } }};
}
/** The card's help line (owner 4 Nov), at the top of its drawer (and in the page's card guide, owner 10 Nov). */
export const HelpLine = ({text}: {text?: string}) => (text ? <p className="ui-card-help" data-card-help="">{text}</p> : null);
const cardBody = (c: GridCard) => <><HelpLine text={c.help} /><ProvenanceLine label={c.provenance} />{c.detail}</>;
function LiveCardBody({store, id, fallback}: {store: CardStore; id: string; fallback: GridCard}) {
  const cards = useSyncExternalStore(store.subscribe, store.get, store.get);
  return cardBody(cards.find((x) => x.id === id) || fallback);
}

const asMs = (v: string | number | null | undefined) => (typeof v === 'number' ? (v < 1e12 ? v * 1000 : v) : v ? Date.parse(v) : NaN);

interface Drag { id: string; over: string | null }

/** Owner 30 Oct / 12 Nov 2026: a card title opens the popup only when the card has a detail view (source, time, how
 *  the figure is worked out, history or breakdown); a "more" part opens in place, so a popup of it only repeated the
 *  card, and the title is then a plain heading (no chevron). */
export const titleOpensDrawer = (c: Pick<GridCard, 'detail'>) => Boolean(c.detail);

function CardView({c, cols, now, open, onFold, grown, onMore, store, grip, drop, offMarket = false}: {c: GridCard; cols: number | null; now: number | null; open: boolean; onFold: () => void;
  grown: boolean; onMore: () => void; store: CardStore; grip: ReactNode; drop: boolean; offMarket?: boolean}) {
  const drawer = useDrawer();
  const w = Math.min(Math.max(1, c.w || 1), cols ?? Infinity);   // before the width is known: its own width (CSS flow)
  // T-1445: a fresh card shows no age (its exact time is the title tooltip); stale / closed / no data show one coarse chip
  const age = c.asOf !== undefined && now !== null ? (ageChip as (o: object) => {chip: string; exact: string; state: string; tone: string})({asOf: c.asOf, now, staleAfterS: c.staleAfterS, closed: c.closed ?? offMarket}) : null;   // X5: off-market never STALE by the clock
  const state = c.state === 'na' ? 'na' : c.state === 'stale' || age?.state === 'stale' ? 'stale' : 'ok';
  const openDrawer = () => drawer.open({id: `card:${c.id}`, title: c.title, state: c.chip || null, body: <LiveCardBody store={store} id={c.id} fallback={c} />});
  const at = asMs(c.asOf);
  const sum = open ? '' : foldSummary(c.count, Number.isFinite(at) ? at : null);
  const bodyId = `card-body-${c.id}`;
  const urgencyWord = c.urgency && !c.calm ? URGENCY_WORDS[c.urgency] || '' : '';
  return (
    <article className="ui-card" data-card={c.id} data-urgency={c.urgency} data-state={state} data-cols={w} data-folded={open ? undefined : true} data-drop={drop || undefined}
      data-scroll={c.scroll ? '' : undefined}
      style={w > 1 ? {gridColumn: `span ${w}`} : undefined}>
      <header className="ui-card-head">
        {grip}
        <button type="button" className="ui-fold-btn" data-card-fold="" aria-expanded={open} aria-controls={bodyId}
          aria-label={`${open ? 'Fold' : 'Open'} ${c.title}${sum ? `, ${sum}` : ''}`} onClick={onFold} />
        {/* owner 30 Oct / 12 Nov: a title opens the popup only when the card has a detail view; otherwise it is a plain heading */}
        {titleOpensDrawer(c)
          ? <button type="button" className="ui-card-title" onClick={openDrawer} title={age?.exact ? `Open the details · ${age.exact}` : 'Open the details'}>{c.title}</button>
          : <h3 className="ui-card-title" data-plain="" title={age?.exact || undefined}>{c.title}</h3>}
        {/* drawn only when it has something, so a chip that arrives later is inserted, never shifts a box (CLS 0) */}
        {c.chip || c.provenance || age?.chip || (c.full && open) || sum || urgencyWord ? <span className="ui-card-right">
          {/* T-2875: act now / watch said in the one urgency's words and colour on every page (info says nothing) */}
          {urgencyWord ? <span className="ui-urgency" data-urgency={c.urgency} data-urgency-word="">{urgencyWord}</span> : null}
          {sum ? <span className="ui-fold-sum" data-fold-summary="">{sum}</span> : null}
          <ProvenanceChip label={c.provenance} context="backtest" />
          {c.chip || null}
          {age?.chip ? <span className="ui-age" data-state={age.state} data-tone={age.tone}>{age.chip}</span> : null}
          {c.full && open ? <button type="button" className="ui-btn" data-card-more="" aria-expanded={grown} onClick={onMore}>{grown ? 'less' : 'more'}</button> : null}
        </span> : null}
      </header>
      {open ? <>
        <div className="ui-card-body" id={bodyId} data-card-body="" role="region" aria-label={typeof c.title === 'string' ? c.title : 'Card'}>
          {state === 'na' ? <UnavailableState reason={c.reason || 'no answer from its source'} lastGood={c.lastGood} /> : <>{c.body}{grown && c.full ? c.full : null}</>}
        </div>
        {c.footer ? <footer className="ui-card-foot">{c.footer}</footer> : null}
      </> : null}
    </article>
  );
}


/** T-3663 (owner 16 Nov 2026): a full-row item (layout.json grid.fullRow): the whole width of the page under the card
 *  grid, its face always shown (no fold, no "more", no popup: the title is a plain heading). */
function FullRowCard({c, now, offMarket = false, panel = false}: {c: GridCard; now: number | null; offMarket?: boolean; panel?: boolean}) {
  const age = c.asOf !== undefined && now !== null ? (ageChip as (o: object) => {chip: string; exact: string; state: string; tone: string})({asOf: c.asOf, now, staleAfterS: c.staleAfterS, closed: c.closed ?? offMarket}) : null;   // X5: off-market never STALE by the clock
  const state = c.state === 'na' ? 'na' : c.state === 'stale' || age?.state === 'stale' ? 'stale' : 'ok';
  return (
    <article className="ui-card" data-card={c.id} data-full-row={panel ? undefined : ''} data-panel={panel ? '' : undefined} data-urgency={c.urgency} data-state={state}>
      <header className="ui-card-head">
        <h3 className="ui-card-title" data-plain="" title={age?.exact || undefined}>{c.title}</h3>
        {c.chip || c.provenance || age?.chip ? <span className="ui-card-right"><ProvenanceChip label={c.provenance} context="backtest" />{c.chip || null}{age?.chip ? <span className="ui-age" data-state={age.state} data-tone={age.tone}>{age.chip}</span> : null}</span> : null}
      </header>
      <div className="ui-card-body" data-card-body="" role="region" aria-label={typeof c.title === 'string' ? c.title : 'Card'}>
        {state === 'na' ? <UnavailableState reason={c.reason || 'no answer from its source'} lastGood={c.lastGood} /> : <>{c.body}{c.full || null}</>}
      </div>
      {c.footer ? <footer className="ui-card-foot">{c.footer}</footer> : null}
    </article>
  );
}

/** T-3799 (owner 17 Nov 2026): the same card face for a card a page lays out itself outside its grid (Home's index block:
 *  the chosen index's chart, heatmap, moves and sectors beside its switcher). The page places it; the face, the age chip
 *  and the unavailable state are the grid's own. */
export function PanelCard({c}: {c: GridCard}) {
  const now = useAgeNow();
  const offMarket = offMarketMode(useContext(EmptySessionContext));
  return <FullRowCard c={c} now={now} offMarket={offMarket} panel />;
}


/** T-3663 (owner 16 Nov 2026, System is the reference): every page packs with the one rule (placeCards with
 *  layout.json grid); the old `fill` (T-2491), which widened cards into full-width rows, is retired. */
/** `hasList` is read by no rule since T-4030 (a grid beside a side menu is narrower, so its width gives it fewer
 *  columns); the Ideas pages (components/desk) still pass it until step two of T-4030 removes it there and here. */
export default function CardGrid({cards, label = 'Cards'}: {cards: GridCard[]; hasList?: boolean; label?: string}) {
  // UI refinement X20: cards with nothing to show leave the grid for one "Nothing yet" line after it
  const emptyCards = cards.filter((c) => c.empty && !isFullRow(c.id));
  const now = useAgeNow();
  const offMarket = offMarketMode(useContext(EmptySessionContext));   // X5: the shell's one session answer
  const [grown, setGrown] = useState<Record<string, boolean>>({});
  const store = useRef<CardStore | null>(null);
  if (!store.current) store.current = createCardStore(cards);
  useEffect(() => { store.current?.set(cards); }, [cards]);
  const gridRef = useRef<HTMLDivElement>(null);
  // T-4030 / T-3916: the columns the grid's own width holds, capped by the page (owner 16 Nov 2026: 3 per screen, 4 at
  // most on a page of light cards), whatever the number of cards (a lone card is one column wide, never the full width)
  const cols = useFluidCols(gridRef, label);
  // owner 10 Nov 2026: each card's help line goes to the page's one help (About this page), not a "?" on the card
  const helpKey = `grid:${label}:${useId()}`;
  usePageHelpLines(helpKey, cards.map((c) => ({title: typeof c.title === 'string' ? c.title : '', help: c.help || ''})));
  // owner 16 Nov 2026: every card opens with its face shown on every load (layout.json grid.openOnLoad); a fold is for
  // this visit only, never remembered, so no saved state hides a card's face on the next load
  const [folds, setFolds] = useState<Record<string, boolean>>({});
  const setFold = (id: string, open: boolean) => setFolds((f) => ({...f, [id]: open}));
  const [saved, saveOrder, resetOrder] = useSavedOrder(`grid:${label}`);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [said, setSaid] = useState('');
  const focusGrip = useRef<string | null>(null);
  const gridCount = cards.filter((c) => !c.empty && !isFullRow(c.id)).length;
  const canMove = Boolean(cols && cols > 1 && gridCount > 1);
  // T-2555: before the width is known the grips are drawn too (the CSS flow hides them on a phone), so a title never
  // moves sideways when the width arrives
  const showGrip = cols ? canMove : gridCount > 1;
  // T-3663: the fullRow items leave the grid (drawn after it, full width); only the grid cards are packed and moved
  const fullRows = useMemo(() => cards.filter((c) => isFullRow(c.id)), [cards]);
  const ordered = useMemo(() => applyOrder(cards.filter((c) => !c.empty && !isFullRow(c.id)), saved), [cards, saved]);
  const order = ordered.map((c) => c.id);
  const placed = useMemo(() => JSON.stringify([...placedByViewer(order, cards.filter((c) => !c.empty && !isFullRow(c.id)).map((c) => c.id))]), [order.join(' '), cards]);   // eslint-disable-line react-hooks/exhaustive-deps
  useMasonry(gridRef, cols, `${cols}|${order.join(' ')}|${JSON.stringify(folds)}|${JSON.stringify(grown)}|${placed}`, placed);
  useIsoLayoutEffect(() => {
    if (!focusGrip.current) return;
    gridRef.current?.querySelector<HTMLElement>(`[data-card="${CSS.escape(focusGrip.current)}"] [data-card-grip]`)?.focus();
    focusGrip.current = null;
  });

  const titleOf = (id: string) => cards.find((c) => c.id === id)?.title || id;
  const keyMove = (id: string) => (ev: React.KeyboardEvent) => {
    const delta = ev.key === 'ArrowLeft' || ev.key === 'ArrowUp' ? -1 : ev.key === 'ArrowRight' || ev.key === 'ArrowDown' ? 1 : 0;
    if (!delta) return;
    ev.preventDefault();
    const next = moveBy(order, id, delta);
    focusGrip.current = id;
    saveOrder(next);
    setSaid(`${titleOf(id)}: position ${next.indexOf(id) + 1} of ${next.length}`);
  };
  // pointer: the card under the pointer is marked as the drop place while dragging; on release the dragged card takes
  // its place (no live reorder: a card moved under the pointer swallowed the rest of the drag)
  const pointerMove = (id: string) => (ev: React.PointerEvent<HTMLButtonElement>) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    const grip = ev.currentTarget;
    grip.setPointerCapture?.(ev.pointerId);
    let target: string | null = null;
    setDrag({id, over: null});
    const move = (e: PointerEvent) => {
      const over = (document.elementFromPoint(e.clientX, e.clientY) as HTMLElement | null)?.closest<HTMLElement>('[data-card]');
      const to = over && gridRef.current?.contains(over) && over.dataset.card !== id ? over.dataset.card || null : null;
      if (to !== target) { target = to; setDrag({id, over: to}); }
    };
    const up = () => {
      grip.removeEventListener('pointermove', move); grip.removeEventListener('pointerup', up); grip.removeEventListener('pointercancel', up);
      setDrag(null);
      if (!target) return;
      const next = moveTo(order, id, order.indexOf(target));
      saveOrder(next);
      setSaid(`${titleOf(id)}: position ${next.indexOf(id) + 1} of ${next.length}`);
    };
    grip.addEventListener('pointermove', move); grip.addEventListener('pointerup', up); grip.addEventListener('pointercancel', up);
  };

  return (
    <>
      {canMove && saved ? <div className="ui-grid-tools">
        <button type="button" className="ui-btn" data-grid-reset="" onClick={() => { resetOrder(); setSaid('Card order reset to the page order'); }}>Reset card order</button>
      </div> : null}
      {/* T-2555: before the width is known (server render, hydration) every card is drawn in the CSS flow
          (data-grid-flow, ui.css): the breakpoint's columns fitted to the grid, so titles and loading skeletons show on
          the first paint; useMasonry then keeps the places the flow drew (keepFlow), so nothing moves when it arrives */}
      <div ref={gridRef} className="ui-grid" role="region" aria-label={label} data-grid-cols={cols ?? ''} data-grid-flow={cols ? undefined : 'css'}
        data-dragging={drag ? drag.id : undefined}
        style={{[cols ? '--cols' : '--cols-max']: String(cols || pageColsCap(label, LAYOUT.grid))} as React.CSSProperties}>
        {ordered.map((c) => (
          <CardView key={c.id} c={c} cols={cols} now={now} offMarket={offMarket} store={store.current as CardStore} drop={drag?.over === c.id}
            open={folds[c.id] ?? LAYOUT.grid.openOnLoad} onFold={() => setFold(c.id, !(folds[c.id] ?? LAYOUT.grid.openOnLoad))}
            grown={Boolean(grown[c.id])} onMore={() => setGrown((g) => ({...g, [c.id]: !g[c.id]}))}
            grip={showGrip ? <button type="button" className="ui-card-grip" data-card-grip="" aria-label={`Move ${c.title} (drag, or arrow keys)`}
              title="Drag to move this card (or focus it and use the arrow keys)" onPointerDown={pointerMove(c.id)} onKeyDown={keyMove(c.id)} /> : null} />))}
      </div>
      {fullRows.length ? <div className="ui-full-rows" data-full-rows="">{fullRows.map((c) => <FullRowCard key={c.id} c={c} now={now} offMarket={offMarket} />)}</div> : null}
      {emptyCards.length ? <p className="ui-card ui-grid-empty" data-grid-empty="">Nothing yet: {emptyCards.map((c) => c.title).join(' · ')}</p> : null}
      <p className="ui-sr" aria-live="polite">{said}</p>
    </>
  );
}

export {CardGrid};
