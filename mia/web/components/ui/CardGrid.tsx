'use client';
// T-1398 (T-1394 section 3.3): the card grid and its card on the shared core. Columns follow the layout breakpoint
// (lib/ui-core/breakpoint gridCols: 3 / 4 full width, 2 / 3 beside a list, 1 on the phone), rows are always
// LAYOUT.rows equal half-height rows that fill the grid area, placement is lib/ui-core/layoutCards (reading order,
// first fit, at most LAYOUT.maxCards with a "More (n)" card, then each card grows down into free cells), so no slot is
// blank and the page never scrolls; a card's body scrolls inside. "more" grows a card one row in place when the cell
// below is free, else opens the drawer; the title opens the drawer. The grid renders after mount, once the width is
// known (the area is reserved, so nothing shifts). Presentation only.
import {useMemo, useState, useSyncExternalStore, type ReactNode} from 'react';
import {LAYOUT} from '@/lib/ui-layout.js';
import {layoutCards} from '@/lib/ui-core/layout-cards.js';
import {gridCols} from '@/lib/ui-core/breakpoint.js';
import {ageOf} from './KpiStrip';
import {useDrawer} from './Drawer';
import {useNow} from './use-now';
import {UnavailableState} from './StateLine';

export interface GridCard {
  id: string;
  title: string;
  body?: ReactNode;
  /** extra detail shown when the card is grown (or in the drawer) */
  full?: ReactNode;
  footer?: ReactNode;
  /** a chip shown right of the title (state word); the age chip is drawn from asOf */
  chip?: ReactNode;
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

function CardView({p, now, grown, onMore}: {p: {card: GridCard; r0: number; c0: number; w: number; h: number}; now: number | null; grown: boolean; onMore: (id: string) => void}) {
  const drawer = useDrawer();
  const c = p.card;
  const style = {gridColumn: `${p.c0 + 1} / span ${p.w}`, gridRow: `${p.r0 + 1} / span ${p.h}`};
  const age = c.asOf !== undefined && now !== null ? ageOf({asOf: c.asOf, now, staleAfterS: c.staleAfterS, closed: c.closed}) : null;
  const state = c.state === 'na' ? 'na' : c.state === 'stale' || age?.state === 'stale' ? 'stale' : 'ok';
  const tall = p.h >= 2 || grown;
  const open = () => drawer.open({id: `card:${c.id}`, title: c.title, state: c.chip || null,
    body: c.detail || <>{c.body}{c.full || null}{c.footer ? <p className="ui-state">{c.footer}</p> : null}</>});
  return (
    <article className="ui-card" data-card={c.id} data-state={state} data-rows={p.h} data-cols={p.w} style={style}>
      <header className="ui-card-head">
        <button type="button" className="ui-card-title" onClick={open} title="Open the details">{c.title}</button>
        {/* drawn only when it has something, so a chip that arrives later is inserted, never shifts a box (CLS 0) */}
        {c.chip || (age && age.state !== 'unavailable') || c.full ? <span className="ui-card-right">
          {c.chip || null}
          {age && age.state !== 'unavailable' ? <span className="ui-age" data-state={age.state} data-tone={age.tone}>{age.text}</span> : null}
          {c.full && !tall ? <button type="button" className="ui-btn" data-card-more="" onClick={() => onMore(c.id)}>more</button> : null}
          {c.full && grown ? <button type="button" className="ui-btn" data-card-more="" onClick={() => onMore(c.id)}>less</button> : null}
        </span> : null}
      </header>
      {/* a card body scrolls inside (spec 3.3): it takes keyboard focus so a body with no control of its own can still be
          scrolled from the keyboard (axe scrollable-region-focusable, t617 on Trades › Holdings) */}
      <div className="ui-card-body" tabIndex={0} role="region" aria-label={typeof c.title === 'string' ? c.title : 'Card'}>
        {state === 'na' ? <UnavailableState reason={c.reason || 'no answer from its source'} lastGood={c.lastGood} /> : <>{c.body}{tall && c.full ? c.full : null}</>}
      </div>
      {c.footer ? <footer className="ui-card-foot">{c.footer}</footer> : null}
    </article>
  );
}

function MoreCard({p}: {p: {card: {id: string; title: string; cards: GridCard[]}; r0: number; c0: number; w: number; h: number}}) {
  const drawer = useDrawer();
  const rest = p.card.cards;
  const style = {gridColumn: `${p.c0 + 1} / span ${p.w}`, gridRow: `${p.r0 + 1} / span ${p.h}`};
  return (
    <button type="button" className="ui-card ui-card-more" data-card="more" data-more-count={rest.length} style={style}
      onClick={() => drawer.open({id: 'card:more', title: p.card.title, body: rest.map((c) => (
        <section key={c.id} data-more-item={c.id}><h3 className="ui-card-title">{c.title}</h3>{c.state === 'na' ? <UnavailableState reason={c.reason || ''} lastGood={c.lastGood} /> : <>{c.body}{c.full || null}</>}</section>))})}>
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

export default function CardGrid({cards, hasList = false, label = 'Cards'}: {cards: GridCard[]; hasList?: boolean; label?: string}) {
  const cols = useGridCols(hasList);
  const now = useNow();
  const drawer = useDrawer();
  const [grown, setGrown] = useState<string | null>(null);
  // a card that is empty for the whole session is left out by the page; here every given card is placed
  // spec 3.6: on a phone (one column) every card is stacked at its natural height; the 4-row capacity and the More card
  // are the desktop grid's (they hid every Trades card after the third behind More on a phone)
  const base = useMemo(() => (cols === 1 ? cards.map((c, i) => ({card: {...c, w: 1, h: 1}, r0: i, c0: 0, w: 1, h: 1})) as unknown as Placed[]
    : cols ? layoutCards(cards.map((c) => ({...c, w: c.w || 1, h: c.h || 1})), cols, LAYOUT) as unknown as Placed[] : []), [cards, cols]);
  const placed = useMemo(() => (grown ? growOneRow(base, grown, LAYOUT.rows) || base : base), [base, grown]);
  const onMore = (id: string) => {
    if (grown === id) { setGrown(null); return; }
    if (growOneRow(base, id, LAYOUT.rows)) { setGrown(id); return; }
    const c = cards.find((x) => x.id === id);
    if (c) drawer.open({id: `card:${c.id}`, title: c.title, state: c.chip || null, body: c.detail || <>{c.body}{c.full || null}</>});
  };
  return (
    <div className="ui-grid" role="region" aria-label={label} data-grid-cols={cols ?? ''} data-grid-rows={LAYOUT.rows}
      style={cols ? {'--cols': String(cols)} as React.CSSProperties : undefined}>
      {placed.map((p: any) => (p.card.more ? <MoreCard key="more" p={p} /> : <CardView key={p.card.id} p={p} now={now} grown={grown === p.card.id} onMore={onMore} />))}
    </div>
  );
}

export {CardGrid};
