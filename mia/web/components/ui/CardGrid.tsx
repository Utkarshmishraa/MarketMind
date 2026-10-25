'use client';
// T-1398 (T-1394 section 3.3): the card grid and its card on the shared core. Columns follow the layout breakpoint
// (lib/ui-core/breakpoint gridCols: 3 / 4 full width, 2 / 3 beside a list, 1 on the phone), rows are always
// LAYOUT.rows equal half-height rows that fill the grid area, placement is lib/ui-core/layoutCards (reading order,
// first fit, at most LAYOUT.maxCards with a "More (n)" card, then each card grows down into free cells), so no slot is
// blank and the page never scrolls. T-1513: a collapsed card never scrolls inside (lib/ui-core/card-scroll.js): what does not
// fit is behind "Show details" (the drawer); only the config's list cards (layout.json listCards) scroll. "more" grows a card one row in place when the cell
// below is free, else opens the drawer; the title opens the drawer. The grid renders after mount, once the width is
// known (the area is reserved, so nothing shifts). Presentation only.
import {useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode} from 'react';
import {flushSync} from 'react-dom';
import {LAYOUT} from '@/lib/ui-layout.js';
import {layoutCards} from '@/lib/ui-core/layout-cards.js';
import {clipCard, isListCard} from '@/lib/ui-core/card-scroll.js';
import {fitCols, gridCols} from '@/lib/ui-core/breakpoint.js';
import {ageChip} from '@/lib/ui-core/age.js';
import {useDrawer} from './Drawer';
import {useAgeNow} from './use-now';
import {UnavailableState} from './StateLine';
import {drawerText} from './FactRows';   // T-1512: a card's text in the drawer as sentences, not a '·' dump

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

export interface GridCard {
  id: string;
  title: string;
  body?: ReactNode;
  /** extra detail shown when the card is grown (or in the drawer) */
  full?: ReactNode;
  footer?: ReactNode;
  /** a chip shown right of the title (state word); the age chip is drawn from asOf */
  chip?: ReactNode;
  /** the page's shared urgency level for reading order and its cue */
  urgency?: 'act' | 'watch' | 'info';
  asOf?: string | number | null;
  staleAfterS?: number;
  closed?: boolean;
  /** columns and rows it needs (wide chart: w 2, h 2; tall list: h 2) */
  w?: number;
  h?: number;
  nogrow?: boolean;
  /** 'na' = not available (reason + lastGood), 'stale' forced; otherwise from the age */
  state?: 'ok' | 'stale' | 'na';
  reason?: string;
  lastGood?: string;
  /** drawer body (full detail, basis, history); defaults to body + full */
  detail?: ReactNode;
}

const widthStore = {
  subscribe(listener: () => void) { window.addEventListener('resize', listener); return () => window.removeEventListener('resize', listener); },
  get: () => window.innerWidth,
  server: () => null,
};

/** The grid columns for this screen (null before mount). */
export function useGridCols(hasList: boolean): number | null {
  const width = useSyncExternalStore(widthStore.subscribe, widthStore.get, widthStore.server);
  return width === null ? null : gridCols(width, hasList, LAYOUT);
}

/**
 * T-1643: the columns this grid draws: the breakpoint's (useGridCols), fitted to the grid's own width so no card is
 * narrower than the grid's --card-min-w (ui.css; fitCols). At 851 px the 1366 counts gave the Dashboard 169 px cards
 * (titles cut beside "more") and Trades 70 px cards (one word per line). Read before the first paint and on resize.
 */
function useFittedCols(gridRef: React.RefObject<HTMLDivElement | null>, cols: number | null): number | null {
  const [fit, setFit] = useState<{w: number; min: number; gap: number} | null>(null);
  useIsoLayoutEffect(() => {
    const grid = gridRef.current;
    if (!grid) return undefined;
    const read = () => {
      const cs = getComputedStyle(grid);
      const next = {w: grid.clientWidth, min: parseFloat(cs.getPropertyValue('--card-min-w')) || 0, gap: parseFloat(cs.columnGap) || LAYOUT.gap};
      setFit((prev) => (prev && prev.w === next.w && prev.min === next.min && prev.gap === next.gap ? prev : next));
    };
    read();
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(read) : null;
    ro?.observe(grid);
    return () => ro?.disconnect();
  }, [gridRef]);
  return cols && fit ? fitCols(cols, fit.w, fit.min, fit.gap) : cols;
}

// T-1607: a card's drawer shows the card as it is NOW. The drawer keeps the body it was opened with, so a body built from
// the card at the click froze there (the Desk's AI note in "More (n)" stayed "Asking the AI assistant…" after its answer
// came). The grid publishes its current cards to a small store; the drawer body reads the card by id from it.
interface CardStore { get: () => GridCard[]; subscribe: (fn: () => void) => () => void; set: (cards: GridCard[]) => void }
function createCardStore(cards: GridCard[]): CardStore {
  let cur = cards;
  const subs = new Set<() => void>();
  return {get: () => cur, subscribe: (fn) => { subs.add(fn); return () => { subs.delete(fn); }; },
    set: (next) => { if (next !== cur) { cur = next; subs.forEach((fn) => fn()); } }};
}
const cardBody = (c: GridCard) => c.detail || <>{drawerText(c.body)}{drawerText(c.full) || null}{c.footer ? <p className="ui-state">{c.footer}</p> : null}</>;
function LiveCardBody({store, id, fallback}: {store: CardStore; id: string; fallback: GridCard}) {
  const cards = useSyncExternalStore(store.subscribe, store.get, store.get);
  return cardBody(cards.find((x) => x.id === id) || fallback);
}
function LiveMoreBody({store, rest}: {store: CardStore; rest: GridCard[]}) {
  const cards = useSyncExternalStore(store.subscribe, store.get, store.get);
  return <>{rest.map((r) => { const c = cards.find((x) => x.id === r.id) || r; return (
    <section key={c.id} data-more-item={c.id}><h3 className="ui-card-title">{c.title}</h3>{c.state === 'na' ? <UnavailableState reason={c.reason || ''} lastGood={c.lastGood} /> : <>{drawerText(c.body)}{drawerText(c.full) || null}</>}</section>); })}</>;
}

function CardView({p, now, grown, onMore, plainH, tight, clipped, store}: {p: {card: GridCard; r0: number; c0: number; w: number; h: number}; now: number | null; grown: boolean; onMore: (id: string) => void; plainH: number; tight: boolean; clipped: boolean; store: CardStore}) {
  const drawer = useDrawer();
  const c = p.card;
  const style = {gridColumn: `${p.c0 + 1} / span ${p.w}`, gridRow: `${p.r0 + 1} / span ${p.h}`};
  // T-1445: a fresh card shows no age (its exact time is the title tooltip); stale / closed / no data show one coarse chip
  const age = c.asOf !== undefined && now !== null ? (ageChip as (o: object) => {chip: string; exact: string; state: string; tone: string})({asOf: c.asOf, now, staleAfterS: c.staleAfterS, closed: c.closed}) : null;
  const state = c.state === 'na' ? 'na' : c.state === 'stale' || age?.state === 'stale' ? 'stale' : 'ok';
  // the card's extra detail (`full`) follows the plain layout's height, never a height won by measuring its content
  const tall = plainH >= 2 || grown;
  const open = () => drawer.open({id: `card:${c.id}`, title: c.title, state: c.chip || null, body: <LiveCardBody store={store} id={c.id} fallback={c} />});
  const list = isListCard(c.id, LAYOUT);
  // T-1513: content cut by the card's slot is one click away in the drawer ("more" already offers it when it is shown)
  const details = clipped && !list && !(c.full && !tall);
  return (
    <article className="ui-card" data-card={c.id} data-urgency={c.urgency} data-state={state} data-tight={tight || undefined} data-scroll={list ? 'list' : 'clip'} data-clipped={details || undefined} data-rows={p.h} data-cols={p.w} style={style}>
      <header className="ui-card-head">
        <button type="button" className="ui-card-title" onClick={open} title={age?.exact ? `Open the details · ${age.exact}` : 'Open the details'}>{c.title}</button>
        {/* drawn only when it has something, so a chip that arrives later is inserted, never shifts a box (CLS 0) */}
        {c.chip || age?.chip || c.full || details ? <span className="ui-card-right">
          {c.chip || null}
          {age?.chip ? <span className="ui-age" data-state={age.state} data-tone={age.tone}>{age.chip}</span> : null}
          {c.full && !tall ? <button type="button" className="ui-btn" data-card-more="" onClick={() => onMore(c.id)}>more</button> : null}
          {c.full && grown ? <button type="button" className="ui-btn" data-card-more="" onClick={() => onMore(c.id)}>less</button> : null}
          {/* T-1513: the content this card cuts is in its drawer; the grid's short word, so the title keeps its width */}
          {details ? <button type="button" className="ui-btn" data-card-details="" title="Show details: the whole card in the drawer"
            aria-label={`Show details of ${typeof c.title === 'string' ? c.title : 'this card'}`} onClick={open}>more</button> : null}
        </span> : null}
      </header>
      {/* only a declared list card's body scrolls (T-1513); it takes keyboard focus so it can be scrolled from the keyboard
          (axe scrollable-region-focusable, t617 on Trades › Holdings), and only while it actually scrolls (T-1484: the
          grid's measure sets it), so a card is one tab stop, not its title and then its body under the same name */}
      <div className="ui-card-body" data-card-body="" role="region" aria-label={typeof c.title === 'string' ? c.title : 'Card'}>
        {state === 'na' ? <UnavailableState reason={c.reason || 'no answer from its source'} lastGood={c.lastGood} /> : <>{c.body}{tall && c.full ? c.full : null}</>}
      </div>
      {c.footer ? <footer className="ui-card-foot">{c.footer}</footer> : null}
    </article>
  );
}

function MoreCard({p, store}: {p: {card: {id: string; title: string; cards: GridCard[]}; r0: number; c0: number; w: number; h: number}; store: CardStore}) {
  const drawer = useDrawer();
  const rest = p.card.cards;
  const style = {gridColumn: `${p.c0 + 1} / span ${p.w}`, gridRow: `${p.r0 + 1} / span ${p.h}`};
  return (
    <button type="button" className="ui-card ui-card-more" data-card="more" data-more-count={rest.length} style={style}
      onClick={() => drawer.open({id: 'card:more', title: p.card.title, body: <LiveMoreBody store={store} rest={rest} />})}>
      <span className="ui-card-more-title">{p.card.title}</span>
      <span className="ui-card-more-list">{rest.map((c) => c.title).join(' · ')}</span>
    </button>
  );
}

/** Grow a placed card one row into a free cell below it; null when there is none (the drawer opens instead). */
type Placed = {card: {id: string}; r0: number; c0: number; w: number; h: number};
export function growOneRow<T extends Placed>(placed: T[], id: string, rows: number): T[] | null {
  const p = placed.find((x) => x.card.id === id);
  if (!p) return null;
  const r = p.r0 + p.h;
  if (r >= rows) return null;
  const busy = placed.some((q) => q !== p && q.r0 <= r && r < q.r0 + q.h && q.c0 < p.c0 + p.w && p.c0 < q.c0 + q.w);
  return busy ? null : placed.map((q) => (q === p ? {...q, h: q.h + 1} : q));
}

/**
 * Owner 23 Oct 2026 ("small cards have a scrollbar despite having space"): the rows each card's content needs, measured
 * from the rendered grid (body scrollHeight over clientHeight). The layout then gives a card that many rows when its
 * column has room (lib/ui-core/layout-cards.js); only a card that still does not fit scrolls. Needs only grow while the
 * columns stay the same, so a card cannot flip between two sizes. A card that overflows by only a few pixels (a line
 * and a bit) is not given a row it cannot always have: it gets tighter padding (`tight`, TIGHT_PX) so no scrollbar shows for it.
 */
const TIGHT_PX = 14;
function useCardNeeds(gridRef: React.RefObject<HTMLDivElement | null>, cols: number | null, stacked: boolean) {
  const [needs, setNeeds] = useState<Record<string, number>>({});
  const [tight, setTight] = useState<Record<string, true>>({});
  const [clipped, setClipped] = useState<string>('');
  const clippedRef = useRef('');   // the observers' measure is an older closure: compare with the latest value, not its state
  const colsRef = useRef(cols);
  const measure = (flush = false) => {
    const grid = gridRef.current;
    if (!grid || !cols) return;
    const els = Array.from(grid.querySelectorAll<HTMLElement>('article.ui-card[data-card]'));
    // T-1513: the no-inner-scroll rule on every card (phone included); the cards that cut content show "Show details"
    const cut = els.filter((el) => clipCard(el, isListCard(el.dataset.card, LAYOUT), window)).map((el) => el.dataset.card as string).sort().join(' ');
    if (cut !== clippedRef.current) { clippedRef.current = cut; if (flush) flushSync(() => setClipped(cut)); else setClipped(cut); }
    // T-1484: a list card's body is a tab stop only while its content is taller than the body (it can be scrolled)
    for (const el of els) {
      const body = isListCard(el.dataset.card, LAYOUT) ? el.querySelector<HTMLElement>('.ui-card-body') : null;
      if (body && body.scrollHeight > body.clientHeight + 1) body.setAttribute('tabindex', '0');
      else if (body) body.removeAttribute('tabindex');
    }
    if (stacked) return;
    const ref = els.find((e) => Number(e.dataset.rows) >= 1);
    if (!ref) return;
    const gap = parseFloat(getComputedStyle(grid).rowGap) || LAYOUT.gap;
    const rows = Number(ref.dataset.rows);
    const rowH = (ref.offsetHeight - (rows - 1) * gap) / rows;
    if (!(rowH > 10)) return;
    const found: Record<string, number> = {};
    const foundTight: Record<string, true> = {};
    for (const el of els) {
      const body = el.querySelector<HTMLElement>('.ui-card-body');
      if (!body) continue;
      const extra = body.scrollHeight - body.clientHeight;
      if (extra <= 1) continue;
      if (extra <= TIGHT_PX) foundTight[el.dataset.card as string] = true;
      found[el.dataset.card as string] = Math.ceil((el.offsetHeight + extra + gap) / (rowH + gap) - 0.02);
    }
    const apply = () => { setTight((prev) => (Object.keys(foundTight).some((id) => !prev[id]) ? {...prev, ...foundTight} : prev)); setNeeds((prev) => {
      let next: Record<string, number> | null = null;
      for (const [id, n] of Object.entries(found)) if (n > (prev[id] || 0)) { next = next || {...prev}; next[id] = n; }
      return next || prev;
    }); };
    // data that arrives after the first paint is measured and re-laid-out BEFORE the next paint (observers run ahead of it),
    // so a card never visibly jumps from its small slot to its final one (CLS)
    if (flush) flushSync(apply); else apply();
  };
  useIsoLayoutEffect(() => {
    if (colsRef.current !== cols) { colsRef.current = cols; setNeeds({}); setTight({}); clippedRef.current = ''; setClipped(''); }
    measure();
  });
  useEffect(() => {
    const grid = gridRef.current;
    if (!grid) return undefined;
    const later = () => measure(true);
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(later) : null;
    ro?.observe(grid);
    const mo = new MutationObserver(later);
    mo.observe(grid, {childList: true, subtree: true, characterData: true});
    return () => { ro?.disconnect(); mo.disconnect(); };
  }, [cols, stacked]);
  return {needs, tight, clipped: new Set(clipped ? clipped.split(' ') : [])};
}

export default function CardGrid({cards, hasList = false, label = 'Cards'}: {cards: GridCard[]; hasList?: boolean; label?: string}) {
  const screenCols = useGridCols(hasList);
  // the phone (the breakpoint's one column) stacks cards at their natural height; a desktop grid fitted down to one
  // column (T-1643) keeps the 4-row grid and its More card
  const stacked = screenCols === 1;
  const now = useAgeNow();
  const drawer = useDrawer();
  const [grown, setGrown] = useState<string | null>(null);
  const store = useRef<CardStore | null>(null);
  if (!store.current) store.current = createCardStore(cards);
  useEffect(() => { store.current?.set(cards); }, [cards]);
  const gridRef = useRef<HTMLDivElement>(null);
  const cols = useFittedCols(gridRef, screenCols);
  const {needs, tight, clipped} = useCardNeeds(gridRef, cols, stacked);
  // a card that is empty for the whole session is left out by the page; here every given card is placed
  // spec 3.6: on a phone (one column) every card is stacked at its natural height; the 4-row capacity and the More card
  // are the desktop grid's (they hid every Trades card after the third behind More on a phone)
  const base = useMemo(() => (stacked ? cards.map((c, i) => ({card: {...c, w: 1, h: 1}, r0: i, c0: 0, w: 1, h: 1})) as unknown as Placed[]
    : cols ? layoutCards(cards.map((c) => ({...c, w: c.w || 1, h: c.h || 1, need: needs[c.id]})), cols, LAYOUT) as unknown as Placed[] : []), [cards, cols, needs, stacked]);
  // the plain layout (no measured needs): decides which cards show their extra detail
  const plain = useMemo(() => new Map<string, number>((cols && !stacked ? layoutCards(cards.map((c) => ({...c, w: c.w || 1, h: c.h || 1})), cols, LAYOUT) as unknown as Placed[] : []).map((q) => [q.card.id, q.h])), [cards, cols, stacked]);
  const placed = useMemo(() => (grown ? growOneRow(base, grown, LAYOUT.rows) || base : base), [base, grown]);
  const onMore = (id: string) => {
    if (grown === id) { setGrown(null); return; }
    if (growOneRow(base, id, LAYOUT.rows)) { setGrown(id); return; }
    const c = cards.find((x) => x.id === id);
    if (c) drawer.open({id: `card:${c.id}`, title: c.title, state: c.chip || null, body: <LiveCardBody store={store.current as CardStore} id={c.id} fallback={c} />});
  };
  return (
    <div ref={gridRef} className="ui-grid" role="region" aria-label={label} data-grid-cols={cols ?? ''} data-grid-rows={LAYOUT.rows}
      style={cols ? {'--cols': String(cols)} as React.CSSProperties : undefined}>
      {placed.map((p: any) => (p.card.more ? <MoreCard key="more" p={p} store={store.current as CardStore} /> : <CardView key={p.card.id} p={p} now={now} grown={grown === p.card.id} onMore={onMore} plainH={plain.get(p.card.id) ?? p.h} tight={Boolean(tight[p.card.id])} clipped={clipped.has(p.card.id)} store={store.current as CardStore} />))}
    </div>
  );
}

export {CardGrid};
