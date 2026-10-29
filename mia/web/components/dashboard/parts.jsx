'use client';
// T-395 / T-1402 (T-1394 section 6.1) Dashboard card bodies. Props in, markup out: no fetching, no clock (tested with
// static rendering). The template (components/ui PageLayout) draws the card frame, title, age chip and drawer; these
// draw what is inside. Every visual is drawn from data already on the page; none is invented. No index price, India
// VIX, session, Kite or open risk here: the Market & status panel shows them once.
import {IndexDayLine} from './IndexSpark';
import Popover from '../ui/Popover';
import EmptyState from '../ui/EmptyState';
import styles from './Dashboard.module.css';
import LiveValue from './LiveValue';
import {NOT_AVAILABLE, dir, fromOpen, indexName, isNum, price, rupees, signedPct, signedPts} from './model';
import {LAST_SESSION_SOURCE} from '@/lib/last-session';
import {LAYOUT} from '@/lib/ui-layout.js';
import {GLOSSARY} from './teaching';

export function InfoNote({id, label, text}) {
  // the shared popover: Esc / a click outside close it, focus returns to the (i); it floats above the cards (never cut off)
  return <Popover wrapClassName={styles.whyWrap} triggerClassName={styles.why} panelClassName={styles.whyText} label={label}
    id={`pre-info-${id}`} trigger="ⓘ" width={300}>{text}</Popover>;
}

/** The page's terms, shown in the drawer from the heatmap card's footer (one place, not a page bar). */
export function GlossaryBody() {
  return <dl className={styles.gloss} data-testid="dash-glossary">{GLOSSARY.map(([term, text]) => <div key={term}><dt>{term}</dt><dd>{text}</dd></div>)}</dl>;
}

// ── an index's day: the line through the day (T-1536: its end dot and last five-minute close), the range bar with
// its key, low / high / previous close; never the live price (the Market panel has it) ──────────────────────────────
export function RangeBar({low, high, last, previous, open, reading = false}) {
  const ok = [low, high, last].every(isNum) && Number(high) > Number(low);
  // T-584 / T-2115: while the feed is read, the empty bar keeps its key line, so the card is already its final height
  if (reading) return <><span className={styles.range} aria-label="Day range: reading" data-viz />
    <small className={styles.rangeKey} aria-hidden="true"><span>low</span><span className={styles.rangeKeyMarks}>now</span><span>high</span></small></>;
  if (!ok) return <span className={styles.range} aria-label="Day range unavailable" data-testid="index-range" data-viz />;
  const pos = v => `${Math.min(100, Math.max(0, ((Number(v) - Number(low)) / (Number(high) - Number(low))) * 100))}%`;
  const inside = v => isNum(v) && Number(v) >= Number(low) && Number(v) <= Number(high);
  // the solid mark is where it trades now inside today's range; the number itself is in the Market panel.
  // T-1536: the marks carry a one-line key (they were unlabelled | | □), the ends say low and high
  return (<>
    <span className={styles.range} role="img" data-testid="index-range" data-viz
      aria-label={`Day range ${price(low)} to ${price(high)}${isNum(open) ? `, open ${price(open)}` : ''}${isNum(previous) ? `, previous close ${price(previous)}` : ''}; the solid mark is where it trades now`}>
      {inside(previous) && <i className={styles.markPrev} style={{left: pos(previous)}} />}
      {inside(open) && <i className={styles.markOpen} style={{left: pos(open)}} data-testid="open-marker" />}
      <b style={{left: pos(last)}} />
    </span>
    <small className={styles.rangeKey} data-testid="index-range-key" aria-hidden="true">
      <span>low</span>
      <span className={styles.rangeKeyMarks}>{inside(previous) && <><i className={styles.keyPrev} />prev close</>}
        {inside(open) && <><i className={styles.keyOpen} />open</>}<i className={styles.keyNow} />now</span>
      <span>high</span>
    </small>
  </>);
}

// T-584 / T-2115: `reading` draws the same lines (spark, range, levels, open line) with dashes and the reading state, so
// the card is already its final height while the index feed is read (cards are as tall as their content: no layout shift)
export function IndexToday({row, phase, spark, can, selected, onSelect, reading = false}) {
  if (reading) row = {symbol: '', provider: null};
  if (!row) return <EmptyState state="unavailable" reason="This index is not in the index feed." />;
  const fo = fromOpen(row, phase);
  const name = indexName(row);
  const rangeAvailable = isNum(row.low) && isNum(row.high) && (Number(row.high) > Number(row.low) || !['EARLY', 'PREOPEN'].includes(phase?.id));
  return (
    <div className={styles.idx} data-index={row.symbol}>
      {row.move_label ? <small className={styles.dim}>{row.move_label}</small> : null}
      {/* T-1086: off-market, no live Kite read: the last session's close and move, labelled above, never live */}
      {row.source === LAST_SESSION_SOURCE && isNum(row.last) ? <p className={`${styles.line} ${styles.num}`} data-testid="index-last-close">
        Close {price(row.last)} · <span data-dir={dir(row.change)}>{signedPts(row.change)} ({signedPct(row.percent_change)})</span>
        {' '}<span className={styles.dim} data-testid="index-change-basis">vs previous close</span></p> : null}
      <IndexDayLine symbol={row.symbol} closes={spark} previous={row.previous_close} className={styles.spark} />
      <RangeBar low={row.low} high={row.high} last={row.last} previous={row.previous_close} open={row.open} reading={reading} />
      <p className={`${styles.line} ${styles.num} ${styles.twoLines}`} data-testid="index-levels">
        Low {rangeAvailable ? price(row.low) : '—'} · High {rangeAvailable ? price(row.high) : '—'} · previous close {price(row.previous_close)}</p>
      <p className={`${styles.line} ${styles.num} ${styles.openLine}`}>
        {/* T-2115: the levels and the move keep two lines of room and the button its own line, the same in the reading
            skeleton, so the card is its final height before the numbers land (CLS 0 at every card width) */}
        {reading ? <span className={`${styles.dim} ${styles.openText}`} role="status" aria-label="Loading indices">Reading the index feed…</span>
          : fo ? <span className={styles.openText} data-dir={dir(fo.pts)} title="Now against today's open">from the open {signedPts(fo.pts)} ({signedPct(fo.pct)})</span>
            : <span className={`${styles.dim} ${styles.openText}`}>from the open: after trading opens</span>}
        {can ? <button type="button" className="ui-btn" aria-pressed={selected} onClick={() => onSelect(row.provider)} title={`Load the ${name} companies in the heatmap`}>
          {selected ? 'in the heatmap' : 'show its companies'}</button> : null}
        {/* the reading skeleton keeps the button's room (unseen, not a control), so the line wraps as it will */}
        {reading ? <span className={`ui-btn ${styles.reserve}`} aria-hidden="true">show its companies</span> : null}
      </p>
    </div>
  );
}

/** Breadth as one stacked bar: advancing, unchanged (only when the quoted count is supplied), declining. */
export function BreadthBar({breadth}) {
  if (!isNum(breadth?.advances) || !isNum(breadth?.declines)) return null;
  const quoted = isNum(breadth.quoted) && breadth.quoted >= breadth.advances + breadth.declines ? breadth.quoted : breadth.advances + breadth.declines;
  if (!quoted) return null;
  const flat = quoted - breadth.advances - breadth.declines;
  const w = v => `${(v / quoted) * 100}%`;
  return (
    <span className={styles.breadthBar} role="img" data-testid="breadth-bar" data-viz
      aria-label={`${breadth.advances} advancing, ${breadth.declines} declining${flat ? `, ${flat} unchanged` : ''} of ${quoted} quoted`}>
      <i data-dir="up" style={{width: w(breadth.advances)}} />
      {flat > 0 && <i data-flat style={{width: w(flat)}} />}
      <i data-dir="down" style={{width: w(breadth.declines)}} />
    </span>
  );
}

export function BreadthBody({breadth, frozen}) {
  if (!isNum(breadth?.advances)) return <EmptyState state="unavailable" title="Breadth not available" reason={breadth?.sub || 'breadth is not in the index feed'} />;
  return <>
    <BreadthBar breadth={breadth} />
    <p className={styles.line}><span data-dir="up">{breadth.advances} up</span> · <span data-dir="down">{breadth.declines} down</span> · {breadth.sub}</p>
    {frozen ? <p className={styles.dim} data-stale>{frozen}</p> : null}
    <p className={styles.dim}>Through the day: not recorded yet (only the latest count is served).</p>
  </>;
}

// ── levels to watch (pre-market plan) and the pre-open facts ──────────────────────────────────────────────────────
export function LevelsBody({prevRanges, events}) {
  return <dl className={styles.rows}>
    {prevRanges.map(r => <div key={r.symbol}><dt>{r.name} previous day</dt><dd data-unavailable={r.text.startsWith(NOT_AVAILABLE) || undefined}>{r.text}</dd></div>)}
    <div><dt>Events today</dt><dd data-unavailable={events.text.startsWith(NOT_AVAILABLE) || undefined}>{events.text}
      {events.detail && <InfoNote id="events-today" label="Events details" text={events.detail} />}</dd></div>
  </dl>;
}

export function PreOpenBody({phaseId, gaps}) {
  return <dl className={styles.rows} data-region="pre">
    {gaps.map(g => <div key={g.symbol}><dt>{phaseId === 'PREOPEN' ? `Indicative pre-open ${g.name} vs previous close` : `Gap ${g.name} (open vs previous close)`}</dt>
      <dd data-unavailable={g.text.startsWith(NOT_AVAILABLE) || undefined} data-dir={dir(g.value)}>{g.text}
        {g.detail && <InfoNote id={`gap-${g.symbol}`} label={`${g.name} pre-open details`} text={g.detail} />}</dd></div>)}
    <div><dt>NIFTY futures pre-open</dt><dd data-unavailable>{NOT_AVAILABLE} · no endpoint provides the F&amp;O pre-open price</dd></div>
    <div><dt>GIFT Nifty</dt><dd data-unavailable>not available from Kite</dd></div>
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
      aria-label={`Best ${best.name} ${signedPct(best.avg)}${worst ? `, worst ${worst.name} ${signedPct(worst.avg)}` : ''}`}>
      {sectors.map(s => {
        const w = scale ? Math.min(50, (Math.abs(s.avg) / scale) * 50) : 0;
        return (
          <li key={s.name} title={`${s.name}: ${signedPct(s.avg)} across ${s.count} priced ${s.count === 1 ? 'company' : 'companies'}`}>
            <span className={styles.secName}>{sectorLabel(s.name)}</span>
            <span className={styles.divTrack} data-viz><i data-dir={dir(s.avg)} style={s.avg >= 0 ? {left: '50%', width: `${w}%`} : {right: '50%', width: `${w}%`}} /></span>
            <span className={styles.num} data-dir={dir(s.avg)}>{signedPct(s.avg)}</span>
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
          <span className={styles.num} data-dir={dir(r.move)}>{signedPct(r.move)}</span>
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

// ── market news: newest headlines, source and outlets; a story naming your stocks is marked ───────────────────────
const outlets = s => (Number.isFinite(Number(s?.verification?.sourceCount)) ? `${Math.max(0, Math.floor(Number(s.verification.sourceCount)))} outlets` : 'outlets ?');
const safeUrl = value => { try { const u = new URL(value); return ['http:', 'https:'].includes(u.protocol) ? u.href : null; } catch { return null; } };

export function NewsBody({news, limit = 3, mine = []}) {
  if (news.loading) return <p className="ui-state">Reading the news feed…</p>;
  if (!news.available) return <EmptyState state="unavailable" title="News not available" reason={news.error || 'the news feed was not read'} />;
  if (!news.stories.length) return <EmptyState title="No stories in the last day" />;
  const named = new Set(mine);
  return <ul className={styles.news} data-testid="dash-news">
    {news.stories.slice(0, limit).map((s, i) => {
      const url = safeUrl(s.url);
      const tickers = (Array.isArray(s.tickers) ? s.tickers : []).map(t => String(typeof t === 'string' ? t : t?.symbol || '').toUpperCase()).filter(Boolean);
      return <li key={s.id || s.url || i} data-mine={tickers.some(t => named.has(t)) || undefined}>
        {url ? <a href={url} target="_blank" rel="noopener noreferrer" title={s.title}>{s.title || 'Untitled story'}</a> : <span title={s.title}>{s.title || 'Untitled story'}</span>}
        <small className={styles.dim}>{tickers.length ? `${tickers.slice(0, 3).join(', ')} · ` : ''}{outlets(s)}</small>
      </li>;
    })}
  </ul>;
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
  const pct = v => `${v < 0 ? '−' : '+'}${Math.abs(v)} %`;
  return <p className={styles.heatKey} data-testid="heat-key" aria-label={`Tile colour: falling orange to rising blue, full colour at ${pct(-cap)} and ${pct(cap)} or more`}>
    <span>{pct(-cap)}</span>
    {steps.slice(0, 3).map(v => <i key={v} style={{background: moveTint(v)}} />)}
    <span>0</span>
    {steps.slice(3).map(v => <i key={v} style={{background: moveTint(v)}} />)}
    <span>{pct(cap)}</span>
    <small>full colour at ±{cap} % or more</small>
  </p>;
}

/** T-2120: the map's layout values (layout.json dashboardHeat) as CSS variables of the map box. */
export function heatVars(colMin = LAYOUT.dashboardHeat.default.colMin) {
  const tile = LAYOUT.dashboardHeat.tile;
  return {'--heat-col-min': `${colMin}px`, '--heat-tile-phone-h': `${tile.phoneMinH}px`, '--heat-move-min': `${tile.moveMin}px`,
    '--heat-move-min-phone': `${tile.phoneMoveMin}px`, '--heat-text-min': `${tile.textMin}px`};
}

export function HeatBody({universe, groups, mode, onOpen, frozen, fresh, colMin = LAYOUT.dashboardHeat.default.colMin}) {
  const greyAll = Boolean(frozen) || fresh.stale;
  return <>
    {universe.error && <p className={styles.notice} role="status">{universe.error}</p>}
    {universe.items.length > 0 && <HeatKey />}
    {universe.status === 'SWITCHING' && <p className={styles.notice} role="status" data-testid="heat-switching">Loading {universe.switchingTo} companies… the map below is still {universe.name}.</p>}
    {frozen ? <p className={styles.dim} data-stale>{frozen}</p> : null}
    <div className={`${styles.heat} ${styles.heatScroll}`} data-frozen={Boolean(frozen) || undefined} data-testid="heatmap" data-mode={mode}
      style={heatVars(colMin)}
      aria-busy={universe.status === 'SWITCHING' || undefined} aria-label={`${universe.name || 'Index'} companies, price move only`}>
      {!universe.items.length && (universe.status === 'LOADING' ? <p className="ui-state" role="status" aria-label="Loading companies">Loading companies…</p>
        : universe.status === 'DEGRADED'
          ? <EmptyState state="unavailable" title="Company prices not available" reason="Kite quotes are not available. Reconnect the broker session in System › Kite. No substitute list is shown." />
          : <EmptyState state="unavailable" title="No company list for this index" reason="There is no verified company list for this index. No substitute list is shown." />)}
      {groups.map(g => (
        <div key={g.name || 'all'} className={styles.sector} data-sector={g.name || undefined}>
          {g.name && <div className={styles.sectorHead} title={`${g.name}: ${g.items.length} ${g.items.length === 1 ? 'company' : 'companies'}${isNum(g.avg) ? `, equal-weighted ${signedPct(g.avg)}` : ''}`}>
            <span>{sectorLabel(g.name)}</span>{isNum(g.avg) && <em data-dir={dir(g.avg)}>{signedPct(g.avg)}</em>}</div>}
          {g.items.map(item => {
            const has = pricedItem(item);
            const lastClose = item.quoteStatus === 'LAST_CLOSE';
            const stale = greyAll || (item.quoteStatus !== 'VALID' && !lastClose);
            const none = item.quoteStatus === 'PENDING' ? 'loading…' : 'no quote';   // T-1328: still being fetched, not absent
            // T-2120 (live check 29 Oct: at the last close every tile showed its price and none its % change): a tile always
            // shows the day's % change; the last-close price is in its label and tooltip
            const value = !has ? none : signedPct(item.dayChangePct);
            const ariaValue = !has ? none : lastClose ? `last close ${rupees(item.currentPrice)} · ${signedPct(item.dayChangePct)}` : signedPct(item.dayChangePct);
            return (
              <button key={item.symbol} type="button" className={styles.tile} data-stale={(has && stale) || undefined} data-missing={!has || undefined}
                data-pending={item.quoteStatus === 'PENDING' || undefined}
                style={has ? {background: moveTint(item.dayChangePct, stale)} : undefined} onClick={() => onOpen(item.symbol)}
                title={`${item.symbol} · ${item.sector}${has && lastClose ? ` · last close ${rupees(item.currentPrice)}` : ''}`}
                aria-label={`${item.symbol} ${ariaValue}, ${item.sector}${frozen ? ', frozen in the closing auction' : ''}. Open research.`}>
                <span className={styles.tileSym}>{item.symbol}</span>
                <LiveValue className={styles.tilePct} value={!has ? null : item.dayChangePct} direction={dir(item.dayChangePct)}>{value}</LiveValue>
              </button>
            );
          })}
        </div>
      ))}
    </div>
  </>;
}

// T-1402 (inventory DASH-26 kept): the ideas waiting on the Desk, premium now vs entry, CHASE / DECIDE. Decisions happen on
// the Desk (the link); the critical and to-decide counts are in the Alert box and the Desk KPIs (one place).
export function ToApproveBody({desk}) {
  return <table className={styles.table} data-testid="to-approve">
    <caption className={styles.caption}>To approve · {desk.label}</caption>
    <thead><tr><th scope="col">Idea</th><th scope="col">Premium now vs entry</th><th scope="col">State</th></tr></thead>
    <tbody>{desk.top.map(t => (
      <tr key={t.key}><th scope="row" className={styles.wrapCell}>{t.name}</th><td className={styles.wrapCell} title={t.facts.title}>{t.facts.text}</td>
        <td>{t.facts.chase ? <span className={styles.tag} data-tone="action" title={`Ask above entry by more than the risk gate's limit${isNum(t.facts.limit) ? ` (${t.facts.limit}%)` : ''}`}>CHASE</span>
          : <span className={styles.tag} data-tone="decide">DECIDE</span>}</td></tr>
    ))}</tbody>
  </table>;
}
