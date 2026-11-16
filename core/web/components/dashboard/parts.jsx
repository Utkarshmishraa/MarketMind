'use client';
// T-395 / T-1402 (T-1394 section 6.1) Dashboard card bodies. Props in, markup out: no fetching, no clock (tested with
// static rendering). The template (components/ui PageLayout) draws the card frame, title, age chip and drawer; these
// draw what is inside. Every visual is drawn from data already on the page; none is invented. No index price, India
// VIX, session, Kite or open risk here: the header strip shows them once.
import {IndexDayLine} from './IndexSpark';
import EmptyState from '../ui/EmptyState';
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
export function RangeBar({low, high, last, open, prevHigh = null, prevLow = null, reading = false}) {
  const ok = [low, high, last].every(isNum) && Number(high) > Number(low);
  // T-584 / T-2115: while the feed is read, the empty bar keeps its key line, so the card is already its final height
  if (reading) return <><span className={styles.range} aria-label="Day range: reading" data-viz />
    <small className={styles.rangeKey} aria-hidden="true"><span className={styles.rangeKeyMarks}>now</span></small></>;
  if (!ok) return <span className={styles.range} aria-label="Day range unavailable" data-testid="index-range" data-viz />;
  // the bar spans today's and yesterday's range, so yesterday's high and low are always on it
  const ends = [low, high, prevHigh, prevLow].filter(isNum).map(Number);
  const lo = Math.min(...ends), hi = Math.max(...ends);
  const pos = v => `${Math.min(100, Math.max(0, ((Number(v) - lo) / (hi - lo)) * 100))}%`;
  const yesterday = isNum(prevHigh) && isNum(prevLow);
  return (<>
    <span className={styles.range} role="img" data-testid="index-range" data-viz
      aria-label={`Today ${price(low)} to ${price(high)}${isNum(open) ? `, open ${price(open)}` : ''}${yesterday ? `, yesterday ${price(prevLow)} to ${price(prevHigh)}` : ''}; the solid mark is where it trades now`}>
      <i className={styles.rangeToday} style={{left: pos(low), width: `calc(${pos(high)} - ${pos(low)})`}} />
      {yesterday ? <><i className={styles.markPrev} style={{left: pos(prevLow)}} data-testid="yesterday-low" />
        <i className={styles.markPrev} style={{left: pos(prevHigh)}} data-testid="yesterday-high" /></> : null}
      {isNum(open) && <i className={styles.markOpen} style={{left: pos(open)}} data-testid="open-marker" />}
      <b style={{left: pos(last)}} />
    </span>
    <small className={styles.rangeKey} data-testid="index-range-key" aria-hidden="true">
      <span className={styles.rangeKeyMarks}>{yesterday && <><i className={styles.keyPrev} />yesterday&apos;s high / low</>}
        {isNum(open) && <><i className={styles.keyOpen} />open</>}<i className={styles.keyNow} />now</span>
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
  return (
    <div className={styles.idx} data-index={row.symbol}>
      {row.move_label ? <small className={styles.dim}>{row.move_label}</small> : null}
      <IndexDayLine symbol={row.symbol} closes={spark} previous={row.previous_close} className={styles.spark} />
      <RangeBar low={row.low} high={row.high} last={row.last} open={row.open} prevHigh={prev?.high} prevLow={prev?.low} reading={reading} />
      {/* UI WP-2 (spec H10, review 16 Nov: monospace sentences over three lines): four small fact tiles of the one tile
          grid (Low, High, Previous close, From open), numbers in tabular figures */}
      <div data-testid="index-levels"><FactTiles label="Today's levels" tiles={[
        {key: 'low', label: 'Low', value: rangeAvailable ? price(row.low) : null},
        {key: 'high', label: 'High', value: rangeAvailable ? price(row.high) : null},
        {key: 'prev', label: 'Previous close', value: isNum(row.previous_close) ? price(row.previous_close) : null},
        {key: 'open', label: 'From the open', value: fo ? signedNumber(fo.pts) : null, unit: fo ? moveText(fo.pct) : undefined, tone: fo ? dir(fo.pts) : undefined},
      ]} />
      {isNum(prev?.high) ? <p className={styles.dim} data-testid="index-yesterday">{prev.text}</p> : null}</div>
      <p className={`${styles.line} ${styles.num} ${styles.openLine}`}>
        {/* T-2115: the levels and the move keep two lines of room and the button its own line, the same in the reading
            skeleton, so the card is its final height before the numbers land (CLS 0 at every card width) */}
        {/* the move from the open is a tile above (UI WP-2 H10); before the open the tile reads "—" */}
        {reading ? <span className={`${styles.dim} ${styles.openText}`} role="status" aria-label="Loading indices">Reading the index feed…</span> : null}
        {can ? <button type="button" className="ui-btn" aria-pressed={selected} aria-label={`${name}: ${selected ? 'in the heatmap' : 'show its companies'}`} onClick={() => onSelect(row.provider)} title={`Load the ${name} companies in the heatmap`}>
          {selected ? 'in the heatmap' : 'show its companies'}</button> : null}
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
  if (!events.groups.length) return <EmptyState state="unavailable" title="Events not available" reason={events.detail} />;
  const all = events.groups.flatMap(g => g.items.map(e => ({when: g.when, e})));
  if (!all.length) return <EventsList events={events} />;
  const {lead, bullets} = leadBullets(all);
  const line = ({when, e}) => <>{`${when} · ${eventText(e)}`}</>;
  return <div data-testid="dash-events-face">
    <p className={styles.eventLead} data-testid="dash-event-lead">{line(lead)}</p>
    {bullets.length ? <ul className={styles.eventBullets}>{bullets.map((x, i) => <li key={i} data-testid="dash-event-bullet">{line(x)}</li>)}</ul> : null}
    <details data-testid="dash-events-more"><summary>more</summary><EventsList events={events} /></details>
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

export function SectorBars({sectors, frozen}) {
  if (!sectors.length) return <EmptyState state="waiting" what="company prices" reason="A sector's move is the average of its priced companies." />;
  const scale = Math.max(0, ...sectors.map(s => Math.abs(s.avg)));
  const best = sectors[0], worst = sectors.length > 1 ? sectors[sectors.length - 1] : null;
  return (
    <ol className={styles.sectorBars} data-stale={Boolean(frozen) || undefined} data-testid="sector-bars"
      aria-label={`Best ${best.name} ${moveText(best.avg)}${worst ? `, worst ${worst.name} ${moveText(worst.avg)}` : ''}`}>
      {sectors.map(s => {
        const w = scale ? Math.min(50, (Math.abs(s.avg) / scale) * 50) : 0;
        return (
          <li key={s.name} title={`${s.name}: ${moveText(s.avg)} across ${s.count} priced ${s.count === 1 ? 'company' : 'companies'}`}>
            <span className={styles.secName}>{sectorLabel(s.name)}</span>
            <span className={styles.divTrack} data-viz><i data-dir={dir(s.avg)} style={s.avg >= 0 ? {left: '50%', width: `${w}%`} : {right: '50%', width: `${w}%`}} /></span>
            <span className={styles.num} data-dir={dir(s.avg)}>{moveText(s.avg)}</span>
            <small className={`${styles.num} ${styles.dim}`}>{s.count}</small>
          </li>
        );
      })}
    </ol>
  );
}

// ── biggest moves: rising and falling side by side as bars, basis vs previous close or vs the open ────────────────
// T-1098: no priced company on either side = waiting for prices; one side empty while the other has rows = nothing today
function MoverRows({rows, side, scale, onOpen, anyPriced}) {
  if (!rows.length) return anyPriced ? <EmptyState title={`No company ${side === 'up' ? 'rising' : 'falling'}`} today />
    : <EmptyState state="waiting" what="company prices" />;
  return (
    <ol className={styles.barList}>
      {rows.map(r => (
        <li key={r.symbol}>
          <button type="button" className={styles.linkBtn} onClick={() => onOpen(r.symbol)} title={`${r.symbol} · ${r.sector}. Open research.`}>{r.symbol}</button>
          <span className={styles.barTrack} data-viz><i data-dir={dir(r.move)} style={{width: `${scale ? Math.min(100, (Math.abs(r.move) / scale) * 100) : 0}%`}} /></span>
          <span className={styles.num} data-dir={dir(r.move)}>{moveText(r.move)}</span>
        </li>
      ))}
    </ol>
  );
}

export function MoversBody({lists, basis, onBasis, onOpen, frozen}) {
  const scale = Math.max(0, ...[...lists.rising, ...lists.falling].map(r => Math.abs(r.move)));
  const anyPriced = lists.rising.length + lists.falling.length > 0;
  return <>
    <nav className={styles.seg} aria-label="Movers basis">
      <button type="button" aria-pressed={basis === 'prev'} onClick={() => onBasis('prev')}>vs previous close</button>
      <button type="button" aria-pressed={basis === 'open'} onClick={() => onBasis('open')}>vs open</button>
    </nav>
    {frozen && <p className={styles.dim} data-stale>{frozen}</p>}
    {lists.unavailable ? <div data-testid="movers-unavailable"><EmptyState state="unavailable" title="Movers not available" reason={lists.unavailable} /></div> : (
      <div className={styles.movers} data-stale={Boolean(frozen) || undefined} data-testid="movers-bars">
        <div><h3 className={styles.h3}>Rising</h3><MoverRows rows={lists.rising} side="up" scale={scale} onOpen={onOpen} anyPriced={anyPriced} /></div>
        <div><h3 className={styles.h3}>Falling</h3><MoverRows rows={lists.falling} side="down" scale={scale} onOpen={onOpen} anyPriced={anyPriced} /></div>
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

export function HeatControls({mode, onMode, choices, more, selected, onSelect}) {
  return (
    <span className={styles.heatCtl}>
      <select className={styles.select} aria-label="Heatmap index" value={selected} onChange={e => e.target.value && onSelect(e.target.value)}>
        {!choices.some(c => c.value === selected) && !more.some(r => r.provider_symbol === selected) && <option value={selected}>{selected.replace(/^NSE:/, '')}</option>}
        {choices.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
        {more.length > 0 && <optgroup label="More indices">{more.map(r => <option key={r.provider_symbol} value={r.provider_symbol}>{r.symbol}</option>)}</optgroup>}
      </select>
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

/** T-2120 / T-2507 H: the map's layout values (layout.json dashboardHeat) as CSS variables of the map box: square tiles of
 * tile.size px, sector columns no narrower than colMin, the map no taller than tile.maxVh. */
export function heatVars() {
  const {colMin, tile} = LAYOUT.dashboardHeat;
  return {'--heat-col-min': `${colMin}px`, '--heat-tile': `${tile.size}px`, '--heat-gap': `${tile.gap}px`,
    '--heat-sym': `${tile.symPx}px`, '--heat-text-min': `${tile.textMin}px`, '--heat-max-h': `${tile.maxVh}vh`};
}

/** `focus` ({symbol, sector}, owner 12 Nov 2026: ?heatmap=SYMBOL): that tile and its sector stand out. */
export function HeatBody({universe, groups, mode, onOpen, frozen, fresh, focus = null}) {
  const greyAll = Boolean(frozen) || fresh.stale;
  return <>
    {universe.error && <p className={styles.notice} role="status">{universe.error}</p>}
    {universe.items.length > 0 && <HeatKey />}
    {universe.status === 'SWITCHING' && <p className={styles.notice} role="status" data-testid="heat-switching">Loading {universe.switchingTo} companies… the map below is still {universe.name}.</p>}
    {frozen ? <p className={styles.dim} data-stale>{frozen}</p> : null}
    {focus ? <p className={styles.dim} data-testid="heat-focus" role="status">{focus.sector ? `${focus.symbol} · ${sectorLabel(focus.sector)}` : `Finding ${focus.symbol} on the map…`}</p> : null}
    <div className={styles.heat} data-frozen={Boolean(frozen) || undefined} data-testid="heatmap" data-mode={mode}
      style={heatVars()}
      aria-busy={universe.status === 'SWITCHING' || undefined} aria-label={`${universe.name || 'Index'} companies, price move only`}>
      {!universe.items.length && (universe.status === 'LOADING' ? <p className="ui-state" role="status" aria-label="Loading companies">Loading companies…</p>
        : universe.status === 'DEGRADED'
          ? <EmptyState state="unavailable" title="Company prices not available" reason="Kite quotes could not be read · log in again on System › Kite" />
          : <EmptyState state="unavailable" title="No company list for this index" reason="There is no verified company list for this index. No substitute list is shown." />)}
      {groups.length > 0 && <div className={styles.heatMap}>{groups.map(g => (
        <div key={g.name || 'all'} className={styles.sector} data-sector={g.name || undefined} data-focus-sector={(focus?.sector && g.name === focus.sector) || undefined}>
          {g.name && <div className={styles.sectorHead} title={`${g.name}: ${g.items.length} ${g.items.length === 1 ? 'company' : 'companies'}${isNum(g.avg) ? `, equal-weighted ${moveText(g.avg)}` : ''}`}>
            <span>{sectorLabel(g.name)}</span>{isNum(g.avg) && <em data-dir={dir(g.avg)}>{moveText(g.avg)}</em>}</div>}
          {g.items.map(item => {
            const has = pricedItem(item);
            const lastClose = item.quoteStatus === 'LAST_CLOSE';
            const stale = greyAll || (item.quoteStatus !== 'VALID' && !lastClose);
            const none = item.quoteStatus === 'PENDING' ? 'loading…' : 'no quote';   // T-1328: still being fetched, not absent
            // T-2120 (live check 29 Oct: at the last close every tile showed its price and none its % change): a tile always
            // shows the day's % change; the last-close price is in its label and tooltip
            const value = !has ? none : moveText(item.dayChangePct);
            const ariaValue = !has ? none : lastClose ? `last close ${exactMoney(item.currentPrice)} · ${moveText(item.dayChangePct)}` : moveText(item.dayChangePct);
            return (
              <button key={item.symbol} type="button" className={styles.tile} data-stale={(has && stale) || undefined} data-missing={!has || undefined}
                data-focus={focus?.symbol === item.symbol || undefined} aria-current={focus?.symbol === item.symbol || undefined}
                data-pending={item.quoteStatus === 'PENDING' || undefined}
                style={has ? {background: moveTint(item.dayChangePct, stale)} : undefined} onClick={() => onOpen(item.symbol)}
                title={`${item.symbol} · ${item.sector}${has && lastClose ? ` · last close ${exactMoney(item.currentPrice)}` : ''}`}
                aria-label={`${item.symbol} ${ariaValue}, ${item.sector}${frozen ? ', frozen in the closing auction' : ''}. Open research.`}>
                <span className={styles.tileSym}>{item.symbol}</span>
                <LiveValue className={styles.tilePct} value={!has ? null : item.dayChangePct} direction={dir(item.dayChangePct)}>{value}</LiveValue>
              </button>
            );
          })}
        </div>
      ))}</div>}
    </div>
  </>;
}
