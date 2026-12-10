'use client';
// T-395 / T-1402 (T-1394 section 6.1) Dashboard card bodies. Props in, markup out: no fetching, no clock (tested with
// static rendering). The template (components/ui PageLayout) draws the card frame, title, age chip and drawer; these
// draw what is inside. Every visual is drawn from data already on the page; none is invented. No index price, India
// VIX, session, Kite or open risk here: the header strip shows them once.
import {useEffect, useRef, useState} from 'react';
import {IndexDayLine} from './IndexSpark';
import EmptyState from '../ui/EmptyState';
import {useDrawer} from '../ui/Drawer';
import FactTiles from '../ui/FactTiles';
import styles from './Dashboard.module.css';
import LiveValue from './LiveValue';
import {NOT_AVAILABLE, dir, eventText, indexName, isNum, price} from './model';
import {fromOpen} from '@/lib/market-day';
import {exactMoney, moveText, signedNumber} from '@/lib/ui-core/money.js';
import {LAYOUT} from '@/lib/ui-layout.js';
import {glossaryFor} from '@/lib/glossary';
import {leadBullets} from '@/lib/lead-bullets';

/** The page's terms, shown in the drawer from the heatmap card's footer (one place, not a page bar). */
export function GlossaryBody() {
  return <dl className={styles.gloss} data-testid="dash-glossary">{glossaryFor('dashboard').map(g => <div key={g.id}><dt>{g.term}</dt><dd>{g.text}</dd></div>)}</dl>;
}

// ── an index's day: the line through the day (T-1536: its end dot and last five-minute close), the range bar with
// yesterday's high / low and today's open marked (T-2507: "Levels to watch" merged into it), and the day's levels in one
// line; never the live price (the header strip has it) ──────────────────────────────────────────────────────────────
export function RangeBar({low, high, last, open, prevHigh = null, prevLow = null, reading = false, what = 'Today'}) {
  const ok = [low, high, last].every(isNum) && Number(high) > Number(low);
  const closed = what === 'Last session';   // the session is over: the mark is the close, never 'now'
  // T-584 / T-2115: while the feed is read, the empty bar keeps its key line, so the card is already its final height
  if (reading) return <><span className={styles.range} aria-label="Day range: reading" data-viz />
    <small className={styles.rangeKey} aria-hidden="true"><span className={styles.rangeKeyMarks}>{closed ? 'close' : 'now'}</span></small></>;
  if (!ok) return <span className={styles.range} aria-label="Day range unavailable" data-testid="index-range" data-viz />;
  // the bar spans today's and yesterday's range, so yesterday's high and low are always on it
  const ends = [low, high, prevHigh, prevLow].filter(isNum).map(Number);
  const lo = Math.min(...ends), hi = Math.max(...ends);
  const pos = v => `${Math.min(100, Math.max(0, ((Number(v) - lo) / (hi - lo)) * 100))}%`;
  const yesterday = isNum(prevHigh) && isNum(prevLow);
  return (<>
    <span className={styles.range} role="img" data-testid="index-range" data-viz
      aria-label={`${what} ${price(low)} to ${price(high)}${isNum(open) ? `, open ${price(open)}` : ''}${yesterday ? `, yesterday ${price(prevLow)} to ${price(prevHigh)}` : ''}; the solid mark is where it ${closed ? 'closed' : 'trades now'}`}>
      <i className={styles.rangeToday} style={{left: pos(low), width: `calc(${pos(high)} - ${pos(low)})`}} />
      {yesterday ? <><i className={styles.markPrev} style={{left: pos(prevLow)}} data-testid="yesterday-low" />
        <i className={styles.markPrev} style={{left: pos(prevHigh)}} data-testid="yesterday-high" /></> : null}
      {isNum(open) && <i className={styles.markOpen} style={{left: pos(open)}} data-testid="open-marker" />}
      <b style={{left: pos(last)}} />
    </span>
    <small className={styles.rangeKey} data-testid="index-range-key" aria-hidden="true">
      {/* T-4307 (live 20 Nov, market closed: '25,514.3 now'; an unlabelled bar): the bar says what it spans and its mark says
          'close' once the session is over */}
      <span className={styles.rangeKeyMarks}>{closed ? 'Last session low to high' : 'Today low to high'}
        {yesterday && <><i className={styles.keyPrev} />yesterday&apos;s high / low</>}
        {isNum(open) && <><i className={styles.keyOpen} />open</>}<i className={styles.keyNow} />{closed ? 'close' : 'now'}</span>
    </small>
  </>);
}

// T-584 / T-2115: `reading` draws the same lines (spark, range, levels, open line) with dashes and the reading state, so
// the card is already its final height while the index feed is read (cards are as tall as their content: no layout shift)
export function IndexToday({row, phase, spark, can, selected, onSelect, prev = null, reading = false}) {
  if (reading) row = {symbol: '', provider: null};
  if (!row) return <EmptyState state="unavailable" reason="This index is not in the index feed." />;
  const fo = fromOpen(row, phase);
  const name = indexName(row);
  const rangeAvailable = isNum(row.low) && isNum(row.high) && (Number(row.high) > Number(row.low) || !['EARLY', 'PREOPEN'].includes(phase?.id));
  const lastSession = Boolean(row.move_label);   // the card's title names the session (Dashboard.jsx indexBlockCards)
  // T-4257 (20 Nov 2026, market closed: Low / High (last session) read "—"): the plan's pdh / pdl are the first source, the row's own
  // last_session high and low the second (againstYesterday reads the same two), so the tile never shows a dash for a session it knows
  const sessionLevels = {low: isNum(prev?.low) ? prev.low : isNum(row.last_session?.low) ? Number(row.last_session.low) : null,
    high: isNum(prev?.high) ? prev.high : isNum(row.last_session?.high) ? Number(row.last_session.high) : null};
  return (
    <div className={styles.idx} data-index={row.symbol}>
      <IndexDayLine symbol={row.symbol} closes={spark} previous={row.previous_close} price={reading ? null : row.last} className={styles.spark} />
      {/* T-3799: an index whose five-minute line is not served says so in words, never a flat or invented line */}
      {!reading && Array.isArray(spark) && spark.length < 2 ? <p className={styles.dim} data-testid="index-no-line">No day line recorded for this index yet</p> : null}
      {lastSession ? <RangeBar low={sessionLevels.low} high={sessionLevels.high} last={row.last} what="Last session" />
        : <RangeBar low={row.low} high={row.high} last={row.last} open={row.open} prevHigh={prev?.high} prevLow={prev?.low} reading={reading} />}
      {/* UI WP-2 (spec H10, review 16 Nov: monospace sentences over three lines): four small fact tiles of the one tile
          grid (Low, High, Previous close, From open), numbers in tabular figures */}
      {/* T-3799 (owner 17 Nov 2026: before the open Low / High / From the open read "—" beside "yesterday 25,172-25,337"):
          a row showing the last session (move_label) shows that session's low, high and move, labelled so; the low and
          high are the plan's (backdrop pdl / pdh), the only read that serves them; "—" where no read does */}
      <div data-testid="index-levels">{lastSession ? <FactTiles label="Last session's levels" tiles={[
        {key: 'low', label: 'Low (last session)', value: isNum(sessionLevels.low) ? price(sessionLevels.low) : null},
        {key: 'high', label: 'High (last session)', value: isNum(sessionLevels.high) ? price(sessionLevels.high) : null},
        {key: 'prev', label: 'Close before it', value: isNum(row.previous_close) ? price(row.previous_close) : null},
      ]} /> : <FactTiles label="Today's levels" tiles={[
        {key: 'low', label: 'Low', value: rangeAvailable ? price(row.low) : null},
        {key: 'high', label: 'High', value: rangeAvailable ? price(row.high) : null},
        {key: 'prev', label: 'Previous close', value: isNum(row.previous_close) ? price(row.previous_close) : null},
        {key: 'open', label: 'From the open', value: fo ? signedNumber(fo.pts) : null, unit: fo ? moveText(fo.pct) : undefined, tone: fo ? dir(fo.pts) : undefined},
      ]} />}
      {isNum(prev?.high) && !lastSession ? <p className={styles.dim} data-testid="index-yesterday">{prev.text}</p> : null}</div>
      <p className={`${styles.line} ${styles.num} ${styles.openLine}`}>
        {/* T-2115: the levels and the move keep two lines of room and the button its own line, the same in the reading
            skeleton, so the card is its final height before the numbers land (CLS 0 at every card width) */}
        {/* the move from the open is a tile above (UI WP-2 H10); before the open the tile reads "—" */}
        {reading ? <span className={`${styles.dim} ${styles.openText}`} role="status" aria-label="Loading indices">Reading the index feed…</span> : null}
        {can ? <button type="button" className="ui-btn" aria-pressed={selected} aria-label={`${name}: ${selected ? 'chosen for this page' : 'choose it for this page'}`} onClick={() => onSelect(row.symbol)} title={`Show this page (the heatmap, every index) for ${name}`}>
          {selected ? 'chosen for this page' : 'choose it for this page'}</button> : null}
        {/* the reading skeleton keeps the button's room (unseen, not a control), so the line wraps as it will */}
        {reading ? <span className={`ui-btn ${styles.reserve}`} aria-hidden="true">show its companies</span> : null}
      </p>
    </div>
  );
}

// ── events: today's, and the next session's once the market has closed (model.js eventsView groups) ────────────────
/** T-3637 (owner 15 Nov 2026: a text wall in a narrow column): the nearest event leads, the next few are bullets (each
 *  with its period), the whole list by period behind 'more'. No event at all: the grouped list says so per period. */
export function EventsBody({events}) {
  // opened, the full list by period replaces the short list (it repeats those lines), so no event shows twice
  const [open, setOpen] = useState(false);
  if (!events.groups.length) return <EmptyState state="unavailable" title="Events not available" reason={events.detail} />;
  const all = events.groups.flatMap(g => g.items.map(e => ({when: g.when, e})));
  if (!all.length) return <EventsList events={events} />;
  const {lead, bullets} = leadBullets(all);
  const line = ({when, e}) => <>{`${when} · ${eventText(e)}`}</>;
  return <div data-testid="dash-events-face">
    {open ? null : <>
      <p className={styles.eventLead} data-testid="dash-event-lead">{line(lead)}</p>
      {bullets.length ? <ul className={styles.eventBullets}>{bullets.map((x, i) => <li key={i} data-testid="dash-event-bullet">{line(x)}</li>)}</ul> : null}
    </>}
    <details data-testid="dash-events-more" onToggle={e => setOpen(e.currentTarget.open)}><summary>{open ? 'fewer' : 'more'}</summary><EventsList events={events} /></details>
  </div>;
}

function EventsList({events}) {
  return <dl className={styles.rows} data-testid="dash-events">
    {events.groups.map(g => <div key={g.when}><dt>{g.when}</dt>
      <dd data-unavailable={(!g.items.length && g.empty.startsWith(NOT_AVAILABLE)) || undefined}>{g.items.length
        ? g.items.map((e, i) => <div key={i} data-testid="dash-event">{eventText(e)}{e.source
          ? <small className={styles.dim}> · {e.source}</small> : null}</div>) : <EmptyState
          state={g.empty?.startsWith(NOT_AVAILABLE) ? 'unavailable' : 'none'}
          title={g.empty || 'No recorded events'}
          reason={g.empty?.startsWith(NOT_AVAILABLE) ? 'The event calendar could not supply this period. Check again after the next calendar refresh.' : 'Events appear here when the calendar records them for this period.'}
          today />}</dd></div>)}
    {events.nextListed?.later ? <div key="next-listed" data-testid="dash-next-listed"><dt>Next listed · {events.nextListed.when}</dt>
      <dd>{events.nextListed.text}{events.nextListed.source ? <small className={styles.dim}> · {events.nextListed.source}</small> : null}</dd></div> : null}
  </dl>;
}

// ── sectors: a diverging bar per sector (equal-weighted average move of its priced companies) ────────────────────
export const SECTOR_LABELS = {
  'Financial Services': 'Financials', 'Information Technology': 'Technology',
  'Oil Gas & Consumable Fuels': 'Oil & gas', 'Fast Moving Consumer Goods': 'FMCG',
  'Automobile and Auto Components': 'Autos', 'Telecommunication': 'Telecom',
  'Healthcare': 'Health', 'Construction': 'Building', 'Consumer Durables': 'Durables', 'Construction Materials': 'Materials', 'Metals & Mining': 'Metals',
};
export const sectorLabel = name => SECTOR_LABELS[name] || name;

/** T-3799 (owner 17 Nov 2026: "split this card, use the space and show it more efficiently"): the sectors in two short
 *  columns, rising (strongest first) and falling (weakest first), so the leader and the weakest head their columns; each
 *  row is the name, the move, the company count and a small bar (at most a third of the row, one scale for both). */
export function sectorSides(sectors) {
  return {up: sectors.filter(s => s.avg > 0), down: sectors.filter(s => s.avg < 0).sort((a, b) => a.avg - b.avg), flat: sectors.filter(s => s.avg === 0)};
}

function SectorList({rows, title, scale, testId}) {
  return <div>
    <h3 className={styles.h3}>{title} ({rows.length})</h3>
    {rows.length ? <ol className={styles.sectorBars} data-testid={testId}>{rows.map(s => (
      <li key={s.name} title={`${s.name}: ${moveText(s.avg)} across ${s.count} priced ${s.count === 1 ? 'company' : 'companies'}`}>
        <span className={styles.secName}>{sectorLabel(s.name)}</span>
        <span className={styles.num} data-dir={dir(s.avg)}>{moveText(s.avg)}</span>
        <small className={`${styles.num} ${styles.dim}`}>{s.count}</small>
        <span className={styles.barTrack} data-viz><i data-dir={dir(s.avg)} style={barWidth(s.avg, scale)} /></span>
      </li>))}</ol> : <p className={styles.dim}>None</p>}
  </div>;
}

/** A bar's width in its track (the track itself is at most a third of the row: Dashboard.module.css). */
const barWidth = (v, scale) => ({width: `${scale ? Math.min(100, (Math.abs(v) / scale) * 100) : 0}%`});

export function SectorBars({sectors, frozen}) {
  if (!sectors.length) return <EmptyState state="waiting" what="company prices" reason="A sector's move is the average of its priced companies." />;
  const scale = Math.max(0, ...sectors.map(s => Math.abs(s.avg)));
  const best = sectors[0], worst = sectors.length > 1 ? sectors[sectors.length - 1] : null;
  const {up, down, flat} = sectorSides(sectors);
  // T-4162 (live 19 Nov 2026: every sector up, and an empty "Falling (0) · None" list took half the card): a side with
  // no sector is one short line under the other side's list, which then has the card's whole width
  const none = sectorNone(up, down);
  return (
    <div className={styles.sideCols} data-stale={Boolean(frozen) || undefined} data-testid="sector-bars" role="group"
      aria-label={`Best ${best.name} ${moveText(best.avg)}${worst ? `, worst ${worst.name} ${moveText(worst.avg)}` : ''}`}>
      {up.length ? <SectorList rows={up} title="Rising" scale={scale} testId="sectors-up" /> : null}
      {down.length ? <SectorList rows={down} title="Falling" scale={scale} testId="sectors-down" /> : null}
      {none ? <p className={`${styles.dim} ${styles.sideNote}`} data-testid="sectors-none">{none}</p> : null}
      {flat.length ? <p className={`${styles.dim} ${styles.sideNote}`} data-testid="sectors-flat">Unchanged: {flat.map(s => sectorLabel(s.name)).join(', ')}</p> : null}
    </div>
  );
}

/** T-4162: the one line for a side with no sector ('' when both sides have rows). Pure. */
export const sectorNone = (up, down) => (!down.length && up.length ? 'No sector is falling.' : !up.length && down.length ? 'No sector is rising.' : '');

// ── biggest moves: rising and falling side by side as bars, basis vs previous close or vs the open ────────────────
// T-1098: no priced company on either side = waiting for prices; one side empty while the other has rows = nothing today
// T-3799 (owner 17 Nov 2026): Rising and Falling side by side, the same number of rows each (a shorter side keeps empty
// rows so the two columns line up), each row the name, the move and a small bar (at most a third of the row)
function MoverRows({rows, side, scale, onOpen, anyPriced, length}) {
  if (!rows.length) return anyPriced ? <EmptyState title={`No company ${side === 'up' ? 'rising' : 'falling'}`} today />
    : <EmptyState state="waiting" what="company prices" />;
  return (
    <ol className={styles.barList} data-testid={`movers-${side}`}>
      {rows.map(r => (
        <li key={r.symbol}>
          <button type="button" className={styles.linkBtn} onClick={() => onOpen(r.symbol)} title={`${r.symbol} · ${r.sector}. Open research.`}>{r.symbol}</button>
          <span className={styles.num} data-dir={dir(r.move)}>{moveText(r.move)}</span>
          <span className={styles.barTrack} data-viz><i data-dir={dir(r.move)} style={{width: barWidth(r.move, scale).width}} /></span>
        </li>
      ))}
      {Array.from({length: Math.max(0, length - rows.length)}, (_, i) => <li key={`pad-${i}`} data-pad="" aria-hidden="true" />)}
    </ol>
  );
}

export function MoversBody({lists, basis, onBasis, onOpen, frozen}) {
  const scale = Math.max(0, ...[...lists.rising, ...lists.falling].map(r => Math.abs(r.move)));
  const anyPriced = lists.rising.length + lists.falling.length > 0;
  const length = Math.max(lists.rising.length, lists.falling.length);
  return <>
    <nav className={styles.seg} aria-label="Movers basis">
      <button type="button" aria-pressed={basis === 'prev'} onClick={() => onBasis('prev')}>vs previous close</button>
      <button type="button" aria-pressed={basis === 'open'} onClick={() => onBasis('open')}>vs open</button>
    </nav>
    {frozen && <p className={styles.dim} data-stale>{frozen}</p>}
    {lists.unavailable ? <div data-testid="movers-unavailable"><EmptyState state="unavailable" title="Movers not available" reason={lists.unavailable} /></div> : (
      <div className={styles.sideCols} data-stale={Boolean(frozen) || undefined} data-testid="movers-bars">
        <div><h3 className={styles.h3}>Rising</h3><MoverRows rows={lists.rising} side="up" scale={scale} onOpen={onOpen} anyPriced={anyPriced} length={length} /></div>
        <div><h3 className={styles.h3}>Falling</h3><MoverRows rows={lists.falling} side="down" scale={scale} onOpen={onOpen} anyPriced={anyPriced} length={length} /></div>
      </div>
    )}
  </>;
}

// ── heatmap: sector blocks of the selected index (or one block by move); a tile opens the company research ─────────
const pricedItem = i => isNum(i.dayChangePct) && i.quoteStatus !== 'MISSING';
/** The move at which a tile's tint is full, the same both ways (a symmetric cap: −2 % and +2 % are equally strong). */
export const HEAT_FULL_PCT = 2;
/** Tile tint from the move: the up/down token mixed into the surface, stronger for a bigger move (HEAT_FULL_PCT = full). */
export function moveTint(move, stale = false, base = 'var(--panel2)') {
  if (!isNum(move)) return undefined;
  const strength = Math.round((12 + Math.min(1, Math.abs(Number(move)) / HEAT_FULL_PCT) * 48) * (stale ? 0.45 : 1));
  return `color-mix(in srgb, ${Number(move) >= 0 ? 'var(--up)' : 'var(--down)'} ${strength}%, ${base})`;
}

// owner 16 Nov 2026: the heatmap follows the page's one index choice (home-index.js); its head keeps only the order
export function HeatControls({mode, onMode}) {
  return (
    <span className={styles.heatCtl}>
      <span className={styles.seg} role="group" aria-label="Heatmap order">
        <button type="button" aria-pressed={mode === 'sector'} onClick={() => onMode('sector')}>By sector</button>
        <button type="button" aria-pressed={mode === 'move'} onClick={() => onMode('move')}>By move</button>
      </span>
    </span>
  );
}

/** T-1536: the one-line diverging key of the tile colours, drawn with the tiles' own tint (moveTint), capped both ways. */
export function HeatKey() {
  const cap = HEAT_FULL_PCT, steps = [-cap, -cap / 2, -cap / 8, cap / 8, cap / 2, cap];
  return <p className={styles.heatKey} data-testid="heat-key" aria-label={`Tile colour: falling orange to rising blue, full colour at ${signedNumber(-cap, 1, " %")} / ${signedNumber(cap, 1, " %")}`}>
    <span>{signedNumber(-cap, 1, " %")}</span>
    {steps.slice(0, 3).map(v => <i key={v} style={{background: moveTint(v)}} />)}
    <span>0</span>
    {steps.slice(3).map(v => <i key={v} style={{background: moveTint(v)}} />)}
    <span>{signedNumber(cap, 1, " %")}</span>
    <small>full colour at ±{cap} % or more</small>
  </p>;
}

/** T-2120 / T-2507 H: the map's layout values (layout.json dashboardHeat) as CSS variables of the map box: tiles of at
 * least tile.size px, sector blocks no narrower than colMin. T-3799: no height cap (the map grows with its card; the old
 * tile.maxVh is no longer read). */
export function heatVars(compact = false) {
  const {colMin, tile} = LAYOUT.dashboardHeat;
  if (compact) {
    const c = compactHeatSize();
    return {'--heat-col-min': `${c.colMin}px`, '--heat-tile': `${c.size}px`, '--heat-gap': `${tile.gap}px`,
      '--heat-sym': `${c.symPx}px`, '--heat-text-min': `${c.symPx}px`};
  }
  return {'--heat-col-min': `${colMin}px`, '--heat-tile': `${tile.size}px`, '--heat-gap': `${tile.gap}px`,
    '--heat-sym': `${tile.symPx}px`, '--heat-text-min': `${tile.textMin}px`};
}

/** The longest symbol a tile must hold whole, and the widest monospace advance (layout.json dashboardHeat._tile). */
export const HEAT_SYMBOL_LETTERS = 10;
export const HEAT_MONO_EM = 0.61;
/** T-3799 (owner 17 Nov 2026: "too much space is given to the heatmap, reduce it to half"): Home's map in one column of
 *  three uses smaller tiles: the type two px under layout.json's symPx (never under 10 px) and the smallest square that
 *  still holds the longest symbol whole (HEAT_SYMBOL_LETTERS at HEAT_MONO_EM) inside its 1 px borders, with 2 px air;
 *  a sector block holds two of them and its frame. Derived from the config, no second size list. */
export function compactHeatSize() {
  const {tile} = LAYOUT.dashboardHeat;
  const symPx = Math.max(10, tile.symPx - 2);
  const size = Math.min(tile.size, Math.ceil(HEAT_SYMBOL_LETTERS * HEAT_MONO_EM * symPx) + 4);
  return {size, symPx, colMin: 2 * size + tile.gap + 2 * (tile.gap + 1)};
}

/** T-3799 (owner 17 Nov 2026: "one narrow column of tiles in a wide empty card"): how many equal columns a map of `n`
 *  tiles takes in a box `width` px wide, so its rows are balanced (12 tiles that fit 10 a row draw 6 + 6, never 10 + 2)
 *  and every tile is at least `tile` px. null while the width is unknown (the CSS then fills as many as fit). Pure. */
export function balancedCols(width, n, tile, gap) {
  if (!(width > 0) || !(n > 0)) return null;
  const fit = Math.max(1, Math.floor((width + gap) / (tile + gap)));
  return Math.max(1, Math.ceil(n / Math.ceil(n / fit)));
}

/** The map box's drawn width (ResizeObserver; 0 before the first layout and where there is none, as in a test). */
function useBoxWidth(ref) {
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, [ref]);
  return width;
}

/** One sector block's share of a map row: as wide as its company count (a CSS variable; the rule is in the stylesheet). */
const sectorShare = g => ({'--sector-n': g.items.length});

/** T-3799: the line that stands for the Sectors card when the index has one sector (NIFTY FIN SERVICE, BANKNIFTY):
 *  its name, its equal-weighted move (sign and arrow, never colour alone) and its company count, at the head of the map. */
export function OneSectorLine({group}) {
  return <p className={styles.oneSector} data-testid="heat-one-sector">
    <span>{sectorLabel(group.name)}</span>{isNum(group.avg) ? <em className={styles.num} data-dir={dir(group.avg)}>{moveText(group.avg)}</em> : null}
    <small>{group.items.length} {group.items.length === 1 ? 'company' : 'companies'} · one sector</small>
  </p>;
}

function HeatCell({item, greyAll, frozen, focus, onOpen}) {
  const has = pricedItem(item);
  const lastClose = item.quoteStatus === 'LAST_CLOSE';
  const stale = greyAll || (item.quoteStatus !== 'VALID' && !lastClose);
  const none = item.quoteStatus === 'PENDING' ? 'loading…' : 'no quote';   // T-1328: still being fetched, not absent
  // T-2120 (live check 29 Oct: at the last close every tile showed its price and none its % change): a tile always
  // shows the day's % change; the last-close price is in its label and tooltip
  const value = !has ? none : moveText(item.dayChangePct);
  const ariaValue = !has ? none : lastClose ? `last close ${exactMoney(item.currentPrice)} · ${moveText(item.dayChangePct)}` : moveText(item.dayChangePct);
  return (
    <button type="button" className={styles.tile} data-stale={(has && stale) || undefined} data-missing={!has || undefined}
      data-focus={focus?.symbol === item.symbol || undefined} aria-current={focus?.symbol === item.symbol || undefined}
      data-pending={item.quoteStatus === 'PENDING' || undefined}
      style={has ? {background: moveTint(item.dayChangePct, stale)} : undefined} onClick={() => onOpen(item.symbol)}
      title={`${item.symbol} · ${item.sector}${has && lastClose ? ` · last close ${exactMoney(item.currentPrice)}` : ''}`}
      aria-label={`${item.symbol} ${ariaValue}, ${item.sector}${frozen ? ', frozen in the closing auction' : ''}. Open research.`}>
      <span className={styles.tileSym}>{item.symbol}</span>
      <LiveValue className={styles.tilePct} value={!has ? null : item.dayChangePct} direction={dir(item.dayChangePct)}>{value}</LiveValue>
    </button>
  );
}

/** T-3799 (live 17 Nov 2026 08:59: "All" = NIFTY 500 drew a 623 x 9146 px map and every column of the index block
 *  stretched to it): Home's map is bounded to HEAT_MAX_PX, half the old space. The width lays out the tiles; what does
 *  not fit is left out by a plain rule and said, never scrolled inside and never cut:
 *   - one group (By move, or one sector): the biggest moves either way, as many as fit, in their move order;
 *   - several sectors: as many tile rows per block as fit the bound (one at the least), each block its biggest moves;
 *     sectors that do not fit at all are left out, the biggest by company count kept.
 *  The full map opens in the drawer ("Open the full map"). Pure: (groups, width) in, {groups, hidden, sectorsLeft} out. */
export const HEAT_MAX_PX = 520;
const HEAD_PX = 18;   // a sector block's head line (f12 at 1.2) and its frame
export function boundedGroups(groups, {width, size, gap, colMin, maxPx = HEAT_MAX_PX}) {
  const w = width > 0 ? width : 600;   // before the first layout: a one-of-three column at 1920
  const byAbs = (a, b) => Math.abs(Number(b.dayChangePct) || 0) - Math.abs(Number(a.dayChangePct) || 0);
  const total = groups.reduce((n, g) => n + g.items.length, 0);
  const tileRows = Math.max(1, Math.floor((maxPx + gap) / (size + gap)));
  if (groups.length === 1) {
    const cols = Math.max(1, Math.floor((w + gap) / (size + gap)));
    const fit = cols * tileRows;
    if (groups[0].items.length <= fit) return {groups, hidden: 0, sectorsLeft: 0};
    const keep = new Set([...groups[0].items].sort(byAbs).slice(0, fit).map(i => i.symbol));
    return {groups: [{...groups[0], items: groups[0].items.filter(i => keep.has(i.symbol)), more: groups[0].items.length - fit}], hidden: total - fit, sectorsLeft: 0};
  }
  const perRow = Math.max(1, Math.floor((w + 2 * gap) / (colMin + 2 * gap)));
  const perLine = Math.max(1, Math.floor((w / perRow - 2 * gap - 2 + gap) / (size + gap)));   // tiles across one block
  const blockH = rows => HEAD_PX + rows * (size + gap) + 2 * gap + 2;
  const tall = (n, rows) => Math.ceil(n / perRow) * (blockH(rows) + 2 * gap);
  let rows = Math.max(...groups.map(g => Math.ceil(g.items.length / perLine)));
  while (rows > 1 && tall(groups.length, rows) > maxPx) rows -= 1;
  const fitBlocks = Math.max(1, Math.floor(maxPx / (blockH(rows) + 2 * gap))) * perRow;
  const shown = groups.length <= fitBlocks ? groups : [...groups].sort((a, b) => b.items.length - a.items.length).slice(0, fitBlocks);
  const kept = new Set(shown.map(g => g.name));
  const perBlock = perLine * rows;
  let hidden = 0;
  const out = groups.filter(g => kept.has(g.name)).map(g => {
    if (g.items.length <= perBlock) return g;
    const keep = new Set([...g.items].sort(byAbs).slice(0, perBlock).map(i => i.symbol));
    hidden += g.items.length - perBlock;
    return {...g, items: g.items.filter(i => keep.has(i.symbol)), more: g.items.length - perBlock};
  });
  const left = groups.filter(g => !kept.has(g.name));
  hidden += left.reduce((n, g) => n + g.items.length, 0);
  return {groups: out, hidden, sectorsLeft: left.length};
}

/** The drawer's full map: every company of the index, in the same order, unbounded (the drawer scrolls as a page). */
function FullMapButton({universe, groups, mode, onOpen, frozen, fresh, hidden}) {
  const drawer = useDrawer();
  if (!drawer?.open) return null;
  return <button type="button" className="ui-btn" data-testid="heat-open-full" onClick={() => drawer.open({id: 'heat-full',
    title: `${universe.name || 'Index'} · every company`, body: <HeatBody universe={universe} groups={groups} mode={mode} onOpen={onOpen} frozen={frozen} fresh={fresh} />})}>
    Open the full map ({hidden} more)</button>;
}

/** `focus` ({symbol, sector}, owner 12 Nov 2026: ?heatmap=SYMBOL): that tile and its sector stand out.
 *  T-3799: the map fills its card for any index: one group (By move, or an index of one sector) is one grid of equal
 *  tiles across the whole width in balanced rows (balancedCols); several sectors share each row by company count and
 *  their tiles fill each block. The map grows with its card: no height cap, no inner scroll bar, never sideways. */
export function HeatBody({universe, groups: all, mode, onOpen, frozen, fresh, focus = null, compact = false}) {
  const greyAll = Boolean(frozen) || fresh.stale;
  const box = useRef(null);
  const width = useBoxWidth(box);
  const {tile} = LAYOUT.dashboardHeat;
  const c = compact ? compactHeatSize() : null;
  const size = c ? c.size : tile.size;
  // T-3799: Home's map (compact) is bounded to HEAT_MAX_PX; the drawer's full map is not
  const fit = c ? boundedGroups(all, {width, size, gap: tile.gap, colMin: c.colMin}) : {groups: all, hidden: 0, sectorsLeft: 0};
  const groups = fit.groups;
  const single = groups.length === 1;
  const one = single && groups[0].name ? groups[0] : null;
  const cols = single ? balancedCols(width, groups[0].items.length, size, tile.gap) : null;
  const tiles = g => g.items.map(item => <HeatCell key={item.symbol} item={item} greyAll={greyAll} frozen={frozen} focus={focus} onOpen={onOpen} />);
  return <>
    {universe.error && <p className={styles.notice} role="status">{universe.error}</p>}
    {universe.items.length > 0 && <HeatKey />}
    {one ? <OneSectorLine group={all[0]} /> : null}
    {fit.hidden ? <p className={styles.dim} data-testid="heat-bounded" role="status">{`Biggest moves shown, ${universe.items.length - fit.hidden} of ${universe.items.length}${fit.sectorsLeft ? ` (${fit.sectorsLeft} smaller sectors left out)` : ''} · `}
      <FullMapButton universe={universe} groups={all} mode={mode} onOpen={onOpen} frozen={frozen} fresh={fresh} hidden={fit.hidden} /></p> : null}
    {universe.status === 'SWITCHING' && <p className={styles.notice} role="status" data-testid="heat-switching">Loading {universe.switchingTo} companies… the map below is still {universe.name}.</p>}
    {frozen ? <p className={styles.dim} data-stale>{frozen}</p> : null}
    {focus ? <p className={styles.dim} data-testid="heat-focus" role="status">{focus.sector ? `${focus.symbol} · ${sectorLabel(focus.sector)}` : `Finding ${focus.symbol} on the map…`}</p> : null}
    <div className={styles.heat} data-frozen={Boolean(frozen) || undefined} data-testid="heatmap" data-mode={mode} ref={box}
      style={heatVars(compact)}
      aria-busy={universe.status === 'SWITCHING' || undefined} aria-label={`${universe.name || 'Index'} companies, price move only`}>
      {!universe.items.length && (universe.status === 'LOADING' ? <p className="ui-state" role="status" aria-label="Loading companies">Loading companies…</p>
        : universe.status === 'DEGRADED'
          ? <EmptyState state="unavailable" title="Company prices not available" reason="Kite quotes could not be read · log in again on System › Kite" />
          : <EmptyState state="unavailable" title="No company list for this index" reason="There is no verified company list for this index. No substitute list is shown." />)}
      {single && groups[0].items.length > 0 ? <div className={styles.heatMap} data-single="" data-cols={cols || undefined}
        data-sector={one?.name || undefined} data-focus-sector={(one && focus?.sector === one.name) || undefined}
        style={cols ? {'--heat-cols': cols} : undefined}>{tiles(groups[0])}</div>
        : groups.length > 1 ? <div className={styles.heatMap}>{groups.map(g => (
          <div key={g.name || 'all'} className={styles.sector} data-sector={g.name || undefined} data-focus-sector={(focus?.sector && g.name === focus.sector) || undefined}
            style={sectorShare(g)}>
            {g.name && <div className={styles.sectorHead} title={`${g.name}: ${g.items.length} ${g.items.length === 1 ? 'company' : 'companies'}${isNum(g.avg) ? `, equal-weighted ${moveText(g.avg)}` : ''}`}>
              <span>{sectorLabel(g.name)}{g.more ? <small data-testid="heat-sector-more"> +{g.more}</small> : null}</span>{isNum(g.avg) && <em data-dir={dir(g.avg)}>{moveText(g.avg)}</em>}</div>}
            {tiles(g)}
          </div>
        ))}</div> : null}
    </div>
  </>;
}
