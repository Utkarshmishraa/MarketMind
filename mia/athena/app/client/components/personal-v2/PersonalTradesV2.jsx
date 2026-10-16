'use client';
// T-391 Personal trades v2 (behind ?pt=v2): "one trade, one file, one lesson". A strip with today's figures, a trade list
// (Open now · Closed today · Earlier) and one seven-step trade file; Performance (tables, charts on request) and Journal,
// import and reconcile as separate views. Reads the Trade Tracker personal payloads and GET /api/orchestrator/risk-day
// (T-400) only; computes no risk of its own. Decision support only: nothing here places, modifies or cancels an order.
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {backendFetch} from '@/lib/api-client';
import {athenaBaseUrl, orchestratorBaseUrl, trackerBaseUrl} from '@/lib/backend-transport';
import {defaultRange, fmtInt, fmtRupees, getPersonalAnalytics, getPersonalTrades, isNum, PERSONAL_POLL_ACTIVE_MS, personalPollMs, startClosedTradesPolling, syncPersonal} from '@/lib/personal-trades';
import {markRefreshed, useMiaRefresh} from '@/lib/mia-refresh';
import {demoPolicy} from '@/lib/test-mode';
import {istDateWeekday} from '@/lib/ist-format';
import {useTestMode} from '@/hooks/useTestMode';
import {useNow, usePoll} from '../dashboard-v2/useDashV2';
import CopyKiteSymbol from '../personal/CopyKiteSymbol';
import {
  ageText, allRows, bandLine, budgetLine, buildLanes, closedSummary, defaultRow, FILTERS, readBandOpen, readClosedOpen, writeBandOpen, writeClosedOpen, istDay, istHMS, matchesFilter, readPlan, rowView, stripFigures,
  positionSyncNotice, unavailableText, UNAVAILABLE, kiteReconcile, kiteBreakdown,
} from './model';
import {GLOSSARY, readLearn, TOUR, WHY, writeLearn} from './teaching';
import TradeFile, {Tag} from './TradeFile';
import PerformanceV2 from './PerformanceV2';
import JournalView from './JournalView';
import {hasOpenPosition, LIVE_PRICES_MS, livePriceLine, loadLivePrices, mergeLivePrices} from './live-prices';
import styles from './PersonalTradesV2.module.css';

// T-607: [key, label, short label for the one-row toolbar below 1600 px (the full label stays the button's name)]
const VIEWS = [['trades', 'Trades'], ['performance', 'Performance'], ['journal', 'Journal, import and reconcile', 'Journal']];
const tone = v => (!isNum(v) || Number(v) === 0 ? undefined : Number(v) > 0 ? 'up' : 'down');
const rangeDay = d => (/^\d{4}-\d{2}-\d{2}$/.test(String(d || '')) ? istDateWeekday(`${d}T12:00:00+05:30`) : '—');

// A value gets a brief cue only when this cell changes; the cell keeps its stable day-direction tone.
function tickNumber(value) {
  if (typeof value === 'number') return Number.isFinite(value) ? value : NaN;
  const normalized = String(value ?? '').trim().replace(/[₹,\s]/g, '').replace(/[−–]/g, '-');
  return /^[+-]?\d+(?:\.\d+)?$/.test(normalized) ? Number(normalized) : NaN;
}

export function tickFlash(previous, next, lastFlashAt, now, sameCell = true) {
  if (!sameCell || previous === undefined || previous === next || now - lastFlashAt < 1000) return null;
  const a = tickNumber(previous), b = tickNumber(next);
  return Number.isFinite(a) && Number.isFinite(b) ? (b > a ? 'up' : b < a ? 'down' : 'neutral') : 'neutral';
}

function LiveNumber({value, tone: dayTone, className}) {
  const [flash, setFlash] = useState(null);
  const previous = useRef(undefined);
  const lastFlashAt = useRef(-Infinity);
  useEffect(() => {
    const next = String(value ?? '');
    const cue = tickFlash(previous.current, next, lastFlashAt.current, Date.now());
    previous.current = next;
    if (!cue) return undefined;
    lastFlashAt.current = Date.now();
    setFlash(cue);
    const timer = setTimeout(() => setFlash(null), 400);
    return () => clearTimeout(timer);
  }, [value]);
  return <b className={`${className || ''} ${styles.tickValue}`} data-tone={dayTone} data-flash={flash || undefined}>{value}</b>;
}

function LoadingStrip() {
  return <header className={`${styles.strip} ${styles.band} ${styles.loadingStrip}`} aria-label="Today" aria-busy="true" data-testid="personal-kpi-skeleton">
    <span className={`${styles.bandToggle} ${styles.skeletonToggle}`} aria-hidden="true" />
    <div className={styles.kpiRow}>{Array.from({length: 7}, (_, i) => <div className={styles.k} key={i}><span className={styles.skeletonLabel} /><b className={styles.skeletonValue} /><small className={styles.skeletonBasis} /></div>)}</div>
  </header>;
}

async function getJson(url, {bypassReadCache = false} = {}) {
  let response;
  const init = {cache: 'no-store'};
  // Position polling is faster than the shared transport's 15 s GET cache. A caller-owned signal opts this read out
  // of response sharing so every visible refresh reaches the Tracker for its current snapshot.
  if (bypassReadCache) init.signal = new AbortController().signal;
  try { response = await backendFetch(url, init); } catch { throw new Error('unreachable'); }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`);
  return body || {};
}
export const loadPositionsAll = () => getJson(`${trackerBaseUrl()}/api/tracker/personal/positions?status=all`, {bypassReadCache: true});
export const loadRiskDay = () => getJson(`${orchestratorBaseUrl()}/api/orchestrator/risk-day`);
// T-796: Kite's own Positions view (read-only), to show its figures beside MIA's legs and reconcile the day total
export const loadKitePositions = () => getJson(`${athenaBaseUrl()}/broker/kite/positions`);

// T-532 (T-529 V1/V6): the strip is one row of KPI cells (label, value, one-line basis with the full text in its title);
// the status pills and buttons sit right-aligned on the view row below, so the band has no gaps and no second chip line.
// T-607: the page buttons stay on that row (with the views and the filter chips); the status pills head the trade list.
// T-607 (user 9 Oct): one compact row (label over value + basis), the notes in a column at its end; the toggle folds it to
// one summary line that keeps every warning word (bandLine), and the choice is remembered (readBandOpen / writeBandOpen).
function BandToggle({open, onToggle}) {
  return <button type="button" className={styles.bandToggle} aria-expanded={open} aria-controls="pt-band" onClick={onToggle} data-testid="band-toggle"
    title={open ? 'Fold the day figures into one line' : 'Show the day figures'} aria-label={open ? 'Fold the day figures' : 'Show the day figures'}>
    <span aria-hidden="true">{open ? '▾' : '▸'}</span></button>;
}

function Strip({strip, budget, syncMsg, now, open = true, onToggle}) {
  const afterClose = istHMS(now) >= '15:30:00';
  const k = (label, value, sub, t, testid, extra = {}) => <div className={styles.k} data-testid={testid} {...extra}><span>{label}</span><LiveNumber className={styles.num} tone={t} value={value} /><small title={label === 'Open P&L' ? strip.ageTitle || sub : sub}>{sub}</small></div>;
  const r = strip.risk;
  const g = strip.discipline?.giveBack, e = strip.discipline?.entries;
  const riskSub = r.state === 'ok' ? r.sub : r.state === 'pc-only' ? r.text : [r.reason || r.text.replace(`${UNAVAILABLE}: `, ''), r.floorText, r.noAlert].filter(Boolean).join(' · ');
  if (!open) {
    const line = bandLine(strip, {budget, afterClose});
    return <header className={`${styles.strip} ${styles.band}`} aria-label="Today" data-band="folded" data-stale={strip.stale && !afterClose ? 'true' : undefined}>
      <BandToggle open={false} onToggle={onToggle} />
      <p className={styles.bandLine} id="pt-band" data-testid="band-summary" title={line.title}>
        {line.parts.map((p, i) => <span key={p.key}>{i ? <span className={styles.dim} aria-hidden="true"> · </span> : null}{p.label} <b className={styles.num} data-tone={p.tone}>{p.value}</b></span>)}
      </p>
      {syncMsg ? <p className={styles.budget} role="status">{syncMsg}</p> : null}
    </header>;
  }
  return <header className={`${styles.strip} ${styles.band}`} aria-label="Today" data-stale={strip.stale && !afterClose ? 'true' : undefined}>
    {onToggle ? <BandToggle open onToggle={onToggle} /> : null}
    <div className={styles.kpiRow} id="pt-band">
      {k(strip.realised.label, fmtRupees(strip.realised.value), strip.realised.sub, tone(strip.realised.value), 'strip-realised')}
      {k('Gross today', fmtRupees(strip.gross.value), strip.gross.sub, tone(strip.gross.value))}
      {k('Charges today', `${fmtRupees(strip.charges.value, {signed: false})}${strip.charges.rText ? ` ${strip.charges.rText}` : ''}`, strip.charges.sub)}
      {k('Open P&L', fmtRupees(strip.open.value), `${isNum(strip.open.count) ? `${fmtInt(strip.open.count)} open · ` : ''}${strip.open.sub} · Kite ${strip.lastSync ? afterClose ? 'closed · 15:30' : ageText(strip.age) : UNAVAILABLE}`, strip.stale && !afterClose ? undefined : tone(strip.open.value), 'strip-open')}
      <div className={styles.k} data-testid="strip-risk" data-state={r.state}><span>Loss if every stop fills</span>
        <LiveNumber className={styles.num} tone={r.state === 'unavailable' ? 'act' : undefined} value={r.state === 'ok' ? r.text : UNAVAILABLE} />
        <small title={riskSub}>{riskSub}</small></div>
      {g ? k('Given back from peak', g.text, g.sub, undefined, 'strip-giveback', {'data-state': g.state, title: `Given back from today's peak: a fact, no threshold, nothing blocked (D-006). Basis: ${g.basis}.`}) : null}
      <div className={styles.k} data-testid="strip-entries" data-reached={e?.reached ? 'true' : undefined} title={e ? `Counting basis: ${e.basis}.${e.source ? ` Advisory limit: ${e.source} (D-006: information only, nothing is blocked).` : ''}${e.history ? ` History: ${e.history}.` : ''}` : undefined}><span>Trades today</span>
        <LiveNumber className={styles.num} tone={e?.reached ? 'act' : undefined} value={fmtInt(strip.trades.value)} /><small title={e ? e.sub : strip.trades.sub}>{e ? e.sub : strip.trades.sub}</small></div>
    </div>
    {strip.discipline?.entries?.flag || budget || syncMsg || strip.cash ? <div className={styles.notes}>
      {strip.cash ? <p className={styles.budget} data-testid="kite-cash" data-unavailable={strip.cash.value === null ? 'true' : undefined} title={strip.cash.text}>{strip.cash.text}</p> : null}
      {strip.discipline?.entries?.flag ? <p className={styles.budget} data-testid="entries-advisory" role="note" title={strip.discipline.entries.flag}>{strip.discipline.entries.flag}</p> : null}
      {budget ? <p className={styles.budget} data-testid="daily-budget" data-unavailable={/UNAVAILABLE/.test(budget) ? 'true' : undefined} title={budget}>{budget}</p> : null}
      {syncMsg ? <p className={styles.budget} role="status">{syncMsg}</p> : null}
    </div> : null}
  </header>;
}

/**
 * The status pills (fills sync, live prices, reconcile, read-only, DEMO). T-607: they head the trade list (they describe
 * the rows under them) as one line of small pills that wraps instead of widening the page; each keeps its full text.
 */
function StatusPills({strip, demo, positionsError, now, reconcile, breakdown}) {
  const [expanded, setExpanded] = useState(false);
  const button = useRef(null);
  const panelId = 'kite-reconcile-breakdown';
  useEffect(() => {
    if (!expanded) return undefined;
    const close = event => { if (event.key === 'Escape') { setExpanded(false); button.current?.focus(); } };
    document.addEventListener('keydown', close);
    return () => document.removeEventListener('keydown', close);
  }, [expanded]);
  const afterClose = istHMS(now) >= '15:30:00';
  const syncLabel = strip.lastSync ? `${afterClose ? 'closed · last 15:30 · ' : strip.stale ? 'STALE · ' : ''}fills synced ${istHMS(strip.lastSync)}${afterClose ? '' : ` (${ageText(strip.age)})`}` : `Kite fills: ${positionsError ? UNAVAILABLE : 'not synced yet'}`;
  return <div className={styles.reconcileContainer}><div className={styles.statusActs} role="group" aria-label="Status" data-testid="pt-status">
    <span className={styles.pill} data-tone={strip.stale && !afterClose ? 'act' : undefined} title={strip.ageTitle || syncLabel}>{syncLabel}</span>
    {strip.livePrices ? <span className={styles.pill} data-testid="live-prices" data-tone={afterClose ? undefined : strip.livePrices.delayed || strip.livePrices.stale ? 'act' : undefined} title={afterClose ? 'closed · last 15:30' : strip.livePrices.title || strip.livePrices.text}>{afterClose ? 'closed · last 15:30' : strip.livePrices.text}</span> : null}
    <button type="button" ref={button} aria-expanded={expanded} aria-controls={panelId} onClick={() => setExpanded(value => !value)} className={`${styles.pill} ${styles.reconcileButton}`} data-testid="reconcile-state" data-state={reconcile?.state || 'unavailable'} data-tone={reconcile?.state === 'mismatch' ? 'act' : undefined}
      title={reconcile?.title || 'Kite positions not read yet.'}>{reconcile?.text || `Reconcile: ${UNAVAILABLE}`}</button>
    {demo ? <span className={styles.demo}>DEMO DATA</span> : null}
  </div>{expanded ? <section id={panelId} className={styles.reconcilePanel} aria-label="Kite versus MIA by contract" data-testid="reconcile-breakdown">
    <p>{breakdown?.note || reconcile?.title || 'Kite positions not read yet.'} Press Esc to close.</p>
    <table><thead><tr><th>Contract</th><th>Kite</th><th>MIA FIFO legs</th><th>Difference</th></tr></thead>
      <tbody>{(breakdown?.rows || []).map(row => <tr key={row.symbol} data-contract={row.symbol}>
        <th scope="row">{row.symbol}</th>
        <td>{row.kite || row.symbol === 'Unallocated day P&L' ? fmtRupees(row.kitePnl) : 'not returned'}{row.kite ? <small>Qty {row.kite.qty ?? 'unknown'} · Avg {row.kite.avg == null ? 'not reported' : row.kite.avg.toFixed(2)}</small> : null}</td>
        <td>{fmtRupees(row.miaPnl)}<ul>{row.legs.map((leg, index) => <li key={leg.id ?? index}>{leg.state} leg {index + 1}: qty {leg.qty ?? 'unknown'} · avg {leg.avg == null ? 'unknown' : leg.avg.toFixed(2)} · {leg.pnl === null ? 'P&L unknown' : fmtRupees(leg.pnl)}</li>)}</ul><p>{row.explanation}</p></td>
        <td>{fmtRupees(row.difference)}</td>
      </tr>)}</tbody>
      <tfoot><tr><th>Total</th><td>{breakdown?.kiteTotal == null ? 'unavailable' : fmtRupees(breakdown.kiteTotal)}</td><td>{breakdown?.miaTotal == null ? 'unavailable' : fmtRupees(breakdown.miaTotal)}</td><td>{breakdown?.difference == null ? 'unavailable' : fmtRupees(breakdown.difference)}</td></tr></tfoot>
    </table>
  </section> : null}</div>;
}

/** The page buttons at the end of the toolbar row (T-529 V6; T-607 one row with the views and filters). */
function PageActs({learn, onLearn, onTour, onSync, syncing}) {
  return <div className={styles.pageActs} role="group" aria-label="Page controls">
    <button type="button" className={styles.pill} onClick={onSync} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync now'}</button>
    <button type="button" className={styles.pill} aria-pressed={learn} onClick={onLearn} aria-label={`Learn mode ${learn ? 'on' : 'off'}`} title={`Learn mode ${learn ? 'on' : 'off'}: plain-words notes on this page`}>{learn ? '✓ ' : ''}Learn {learn ? 'on' : 'off'}</button>
    <button type="button" className={styles.pill} onClick={onTour}>Tour</button>
  </div>;
}

function Lane({title, rows, ctx, selectedId, onSelect, viewed}) {
  return <div role="group" aria-label={title}>
    <div className={styles.laneHead}><span>{title}</span><span className={styles.num}>{rows.length}</span></div>
    {rows.map(row => {
      const v = rowView(row, ctx);
      const ready = row.kind === 'closed' && istDay(row.p.exit_at) === istDay(ctx.now) && !viewed?.has(row.id);
      return <button key={row.id} type="button" className={styles.row} aria-current={selectedId === row.id ? 'true' : undefined} onClick={() => onSelect(row.id)} data-testid="trade-row" data-levels={v.levels ? 'true' : undefined}>
        <span className={styles.glyph} data-tier={v.chip.tier} aria-hidden="true" />
        <span className={styles.rMain}><span className={styles.rName}>{v.name}</span><span className={styles.rSub} title={v.priceTitle}>{v.sub}</span>{v.underlying ? <span className={styles.rSpot} data-testid="row-underlying-spot" title={v.underlying.title}>{v.underlying.listText}</span> : null}</span>
      <span className={styles.rSide}>
          <LiveNumber className={styles.num} tone={tone(v.metricValue)} value={v.metric} />
          <span className={styles.rTags}>{v.product ? <Tag tier="info">{v.product}</Tag> : null}{ready ? <Tag tier="ok">REVIEW READY</Tag> : null}<Tag tier={v.chip.tier}>{v.chip.word}</Tag></span>
        </span>
        {v.levels ? <span className={styles.rLevels} role="list" aria-label="Levels" data-testid="row-levels">
          {v.levels.map(l => <span key={l.key} role="listitem" title={l.title}><span className={styles.lvK}>{l.label}</span>{l.secondary ? <span className={styles.lvValues}><LiveNumber className={styles.num} tone={l.tone} value={l.value} /><span className={styles.lvSecondary} title={l.secondaryTitle}>{l.secondary}</span></span> : <LiveNumber className={styles.num} tone={l.tone} value={l.value} />}</span>)}
        </span> : null}
      </button>;
    })}
  </div>;
}

function Glossary({onClose}) {
  return <div className={styles.pop} role="dialog" aria-label="Glossary">
    <button type="button" className={styles.btn} onClick={onClose} style={{float: 'right'}}>Close</button>
    <h3>Glossary</h3>
    <dl className={styles.gloss}>{GLOSSARY.map(([term, what, why, src]) => <div key={term}><dt>{term}</dt><dd>{what} {why} <span className={styles.dim}>{src}</span></dd></div>)}</dl>
  </div>;
}

/** Pure render of the page (tests use it with simulated payloads). */
export function PersonalTradesView(props) {
  const {strip, budget, lanes, filter = 'all', onFilter, range, onRange, selectedId, onSelect, view = 'trades', onView, learn,
    onLearn, tourStep = null, onTour, onTourNext, onTourSkip, ctx, performance, onImported, errors = {}, demo, viewed, onSync, syncing, syncMsg, loading = false, now = ctx?.now ?? Date.now()} = props;
  const positionsNotice = props.positionsNotice || null;
  const [glossary, setGlossary] = useState(false);
  useEffect(() => { if (!learn) setGlossary(false); }, [learn]);
  const rows = allRows(lanes);
  const selected = rows.find(r => r.id === selectedId) || null;
  const pick = list => list.filter(r => matchesFilter(r, filter, ctx));
  const counts = Object.fromEntries(FILTERS.map(([k]) => [k, rows.filter(r => matchesFilter(r, k, ctx)).length]));
  // T-541: collapsed by default while any trade is open (expanded when nothing is open); the user's choice is kept
  const [closedPref, setClosedPref] = useState(null);
  useEffect(() => setClosedPref(readClosedOpen()), []);
  const closedOpen = closedPref ?? !(lanes.open.length || lanes.carried.length);
  const toggleClosed = () => { const next = !closedOpen; setClosedPref(next); writeClosedOpen(next); };
  // T-607: the summary band is open by default; folding it is remembered in this browser
  const [bandOpen, setBandOpen] = useState(true);
  useEffect(() => setBandOpen(readBandOpen()), []);
  const toggleBand = () => { const next = !bandOpen; setBandOpen(next); writeBandOpen(next); };
  const closedSum = closedSummary([...pick(lanes.closedToday), ...pick(lanes.earlier)]);
  // T-532: in the Trades view the footer ends the trade list, so the list and the file are the only scrollers
  const foot = <footer className={styles.foot}>
    <span>Your own Kite trades via the Trade Tracker (fills basis, FIFO). MIA rule levels are decision support, not advice; MIA never places, modifies or cancels an order.</span>
    <span>Personal limits are ADVISORY (D-006).</span>
    {selected ? <span>Kite symbol <CopyKiteSymbol symbol={selected.p.tradingsymbol} exchange={selected.p.exchange} compact /></span> : null}
  </footer>;
  return <main className={styles.root} data-view={view} data-testid="pt-v2">
    {loading ? <LoadingStrip /> : <Strip strip={strip} budget={budget} syncMsg={syncMsg} now={now} open={bandOpen} onToggle={toggleBand} />}
    {tourStep != null ? <div className={styles.tour} role="dialog" aria-label="Page tour"><b>Tour {tourStep + 1} of {TOUR.length}: {TOUR[tourStep][0]}</b><span className={styles.grow}>{TOUR[tourStep][1]}</span>
      <button type="button" className={styles.btn} onClick={onTourNext}>{tourStep + 1 < TOUR.length ? 'Next' : 'Done'}</button><button type="button" className={styles.btn} onClick={onTourSkip}>Skip</button></div> : null}
    {/* T-607: one toolbar row: the views, then (Trades view) the filter chips and the range, then the page buttons */}
    <nav className={styles.views} aria-label="View">
      <div className={styles.viewSeg} role="group" aria-label="Views">
        {VIEWS.map(([k, label, short]) => <button key={k} type="button" aria-pressed={view === k} onClick={() => onView?.(k)} title={label} aria-label={short ? label : undefined}>{view === k ? '✓ ' : ''}{short ? <><span className={styles.viewFull}>{label}</span><span className={styles.viewShort} aria-hidden="true">{short}</span></> : label}</button>)}
      </div>
      {view === 'trades' ? <div className={styles.chips} role="group" aria-label="Filter">
        {FILTERS.map(([k, label]) => <button key={k} type="button" className={styles.chip} aria-pressed={filter === k} onClick={() => onFilter?.(k)}>{filter === k ? '✓ ' : ''}{label} {counts[k]}</button>)}
        {/* T-532 (T-529 V1): the date range sits behind one chip; it only changes the "Earlier" lane */}
        <details className={styles.rangeBox} data-testid="range">
          <summary className={styles.chip} title="Earlier trades in this range">Range {rangeDay(range?.from)} – {rangeDay(range?.to)}</summary>
          <div className={styles.range}>
            <label>From<input type="date" value={range?.from || ''} max={range?.to || undefined} onChange={e => onRange?.({...range, from: e.target.value})} /></label>
            <label>To<input type="date" value={range?.to || ''} min={range?.from || undefined} onChange={e => onRange?.({...range, to: e.target.value})} /></label>
            <span className={styles.dim}>Earlier trades in this range</span>
          </div>
        </details>
      </div> : null}
      <span className={styles.grow} />
      <PageActs learn={learn} onLearn={onLearn} onTour={onTour} onSync={onSync} syncing={syncing} />
      {learn ? <button type="button" className={styles.btn} onClick={() => setGlossary(g => !g)} aria-expanded={glossary}>Glossary</button> : null}
      <a className={styles.link} href="?pt=v1" aria-label="Current page" title="Back to the current Personal trades page (remembered in this browser)"></a>
    </nav>
    {view === 'trades' ? null : <StatusPills strip={strip} demo={demo} positionsError={errors.positions} now={now} reconcile={ctx?.kite} breakdown={ctx?.kiteBreakdown} />}
    {learn && glossary ? <Glossary onClose={() => setGlossary(false)} /> : null}
    {positionsNotice ? <p className={styles.crit} role="alert" data-testid="positions-sync-warning">{positionsNotice}</p> : null}
    {errors.positions ? <p className={styles.crit} role="alert">Trade Tracker positions: {UNAVAILABLE} ({errors.positions}). Showing the last rows read, if any.</p> : null}
    {view === 'trades' ? <div className={styles.grid} data-testid="pt-grid">
      <section className={styles.listCol} aria-label="Your trades">
        <div className={styles.listHead}>
          <StatusPills strip={strip} demo={demo} positionsError={errors.positions} now={now} reconcile={ctx?.kite} breakdown={ctx?.kiteBreakdown} />
          {errors.trades ? <p className={styles.crit} role="alert">Closed trades: {UNAVAILABLE} ({errors.trades})</p> : null}
        </div>
        <div className={styles.list} data-testid="pt-list">
          {lanes.carried.length ? <Lane title="Open · carried" rows={pick(lanes.carried)} ctx={ctx} selectedId={selectedId} onSelect={onSelect} viewed={viewed} /> : null}
          {loading ? <div className={styles.laneSkeleton} aria-label="Loading positions" data-testid="personal-list-skeleton">{Array.from({length: 3}, (_, i) => <i key={i} />)}</div> : <Lane title="Open now" rows={pick(lanes.open)} ctx={ctx} selectedId={selectedId} onSelect={onSelect} viewed={viewed} />}
          {!loading && !lanes.open.length && !lanes.carried.length && !errors.positions && !positionsNotice ? <p className={styles.empty}>No open positions. Nothing open right now, or Kite is not logged in on the live machine.</p> : null}
          {/* T-541 (user 9 Oct: "close trades should be collapsable"): closed trades fold under one header */}
          <button type="button" className={styles.groupHead} aria-expanded={closedOpen} aria-controls="pt-closed-group" onClick={toggleClosed} data-testid="closed-toggle">
            <span aria-hidden="true">{closedOpen ? '▾' : '▸'}</span>
            <span>Closed ({fmtInt(closedSum.count)})</span>
            <span className={styles.num} data-tone={tone(closedSum.net)} title={closedSum.title}>{closedSum.text}</span>
          </button>
          {closedOpen ? <div id="pt-closed-group" data-testid="closed-group">
            <Lane title="Closed today" rows={pick(lanes.closedToday)} ctx={ctx} selectedId={selectedId} onSelect={onSelect} viewed={viewed} />
            <Lane title="Earlier · range" rows={pick(lanes.earlier)} ctx={ctx} selectedId={selectedId} onSelect={onSelect} viewed={viewed} />
            {!lanes.earlier.length && !errors.trades ? <p className={styles.empty}>No earlier trades recorded in this range (an empty day is no trades recorded, not zero).</p> : null}
          </div> : null}
          {foot}
        </div>
      </section>
      <TradeFile key={selected?.id || 'none'} row={selected} ctx={ctx} />
    </div> : null}
    {view === 'performance' ? <PerformanceV2 {...performance} ctx={ctx} /> : null}
    {view === 'journal' ? <JournalView onImported={onImported} /> : null}
    {view === 'trades' ? null : foot}
    {learn && selected ? <p className={styles.dim}>Why this chip: {WHY[rowView(selected, ctx).chip.why] || ''}</p> : null}
  </main>;
}

export default function PersonalTradesV2({config}) {
  const now = useNow(1000);
  const [view, setView] = useState('trades');
  const [filter, setFilter] = useState('all');
  const [range, setRange] = useState(() => defaultRange());
  const [selectedId, setSelectedId] = useState(null);
  const [picked, setPicked] = useState(false);   // true once the user (or a ?trade= link) chose a row
  const [viewed, setViewed] = useState(() => new Set());
  const [learn, setLearn] = useState(false);   // Learn mode default OFF (review should-fix); remembered only when turned on
  useEffect(() => setLearn(readLearn()), []);
  const [tourStep, setTourStep] = useState(null);
  const [trades, setTrades] = useState(null);
  const [tradesError, setTradesError] = useState('');
  const [period, setPeriod] = useState('month');
  const [analytics, setAnalytics] = useState(null);
  const [anaError, setAnaError] = useState('');
  const [syncing, setSyncing] = useState(false);
  const [syncMsg, setSyncMsg] = useState('');
  const plan = readPlan({view});

  // 5 s while the session or a position is open, else 15 s (personalPollMs); usePoll pauses while the tab is hidden
  const [pollMs, setPollMs] = useState(PERSONAL_POLL_ACTIVE_MS);
  const positions = usePoll(useCallback(() => loadPositionsAll(), []), pollMs);
  useEffect(() => { if (positions.data) setPollMs(personalPollMs(positions.data)); }, [positions.data]);
  // 8 Oct: live prices (Kite stream tick, or the REST snapshot labelled delayed) every 1 s while a position is open
  const live = usePoll(useCallback(() => loadLivePrices(backendFetch), []), LIVE_PRICES_MS, hasOpenPosition(positions.data));
  const riskDay = usePoll(useCallback(() => loadRiskDay(), []), 60_000, plan.riskDay);
  const kitePositions = usePoll(useCallback(() => loadKitePositions(), []), 15_000);
  const loadTrades = useCallback(async () => {
    if (range.from && range.to && range.from > range.to) { setTradesError('"From" must be on or before "To".'); return; }
    try { setTrades(await getPersonalTrades(range, backendFetch)); setTradesError(''); }
    catch (e) { setTradesError(e?.message || 'unavailable'); }
  }, [range]);
  const loadAnalytics = useCallback(async () => {
    try { setAnalytics(await getPersonalAnalytics(period, backendFetch)); setAnaError(''); }
    catch (e) { setAnaError(e?.message || 'unavailable'); }
  }, [period]);
  useEffect(() => { loadTrades(); }, [loadTrades]);
  useEffect(() => startClosedTradesPolling(loadTrades, positions.data?.sync?.market === 'OPEN'),
    [loadTrades, positions.data?.sync?.market]);
  useEffect(() => { if (plan.analytics) loadAnalytics(); }, [plan.analytics, loadAnalytics]);
  useMiaRefresh(() => {
    Promise.all([positions.reload(), loadTrades(), plan.riskDay ? riskDay.reload() : null, plan.analytics ? loadAnalytics() : null]).then(() => markRefreshed());
  });

  // deep link ?trade=<position_id> opens that trade's file (shared id with the Tracker)
  useEffect(() => {
    try { const id = new URLSearchParams(window.location.search).get('trade'); if (id) { setSelectedId(id); setPicked(true); } } catch { /* no URL */ }
  }, []);
  // F opens the selected trade's chart (a link to the Live chart page; nothing is requested here before that)
  useEffect(() => {
    const onKey = e => {
      if (e.key !== 'f' && e.key !== 'F') return;
      if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName || '')) return;
      document.querySelector('[data-chart-link="true"]')?.click();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const today = istDay(now);
  // 8 Oct (live-demo rule): a DEMO-flagged positions body is withheld in market hours (no status = withheld), labelled otherwise
  const {status: testStatus} = useTestMode();
  const demoView = demoPolicy(positions.data?.demo === true || String(positions.data?.mode || '').toUpperCase() === 'DEMO', testStatus);
  const merged = useMemo(() => mergeLivePrices(positions.data, live.data), [positions.data, live.data]);
  const posData = demoView.show ? merged : null;
  const positionsNotice = positionSyncNotice(posData?.sync);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const lanes = useMemo(() => buildLanes({positions: posData, trades, now}), [posData, trades, today]);
  const oneR = isNum(riskDay.data?.one_r) ? Number(riskDay.data.one_r)
    : (posData?.items || []).map(p => p?.sizing?.budget).find(isNum) ?? null;
  const strip = stripFigures({day: posData?.day, positions: posData?.items, riskDay: riskDay.data, riskDayError: riskDay.error, sync: posData?.sync,
    asOf: posData?.as_of, now, staleSeconds: config?.staleSeconds});
  strip.livePrices = demoView.show ? livePriceLine(live.data, now) : null;   // 8 Oct: live vs delayed, age counting up
  const kite = demoView.show && kitePositions.data ? kiteReconcile(kitePositions.data, posData, {at: kitePositions.at, error: kitePositions.error, now}) : null;
  const ctx = {kiteBreakdown: kiteBreakdown(kite, posData), config, oneR, now, day: posData?.day, priceQuote: posData?.quote, learn, strip, kite, onStopSaved: () => positions.reload()};

  // T-532 (T-529 V3): until the user picks a row, the first OPEN trade is selected (else the first row). The closed-trades
  // read often answers before the positions read, so an automatic pick moves to the open trade when it arrives; a row
  // the user chose is never replaced.
  useEffect(() => {
    if (picked) return;
    const first = defaultRow(lanes);
    if (first && first.id !== selectedId) setSelectedId(first.id);
  }, [lanes, selectedId, picked]);
  const select = id => { setSelectedId(id); setPicked(true); setViewed(v => new Set(v).add(id)); };

  async function sync() {
    setSyncing(true); setSyncMsg('');
    try { const r = await syncPersonal(backendFetch); setSyncMsg(`Sync ${r?.status || 'requested'}`); await Promise.all([positions.reload(), loadTrades()]); }
    catch (e) { setSyncMsg(`Sync: ${e?.message || 'failed'}`); }
    finally { setSyncing(false); }
  }

  return <PersonalTradesView
    strip={strip} now={now} loading={positions.loading} budget={budgetLine(riskDay.data) || (riskDay.error ? `Daily budget ADVISORY: ${unavailableText(`risk-day ${riskDay.error}`)}` : null)}
    lanes={lanes} filter={filter} onFilter={setFilter} range={range} onRange={setRange} selectedId={selectedId} onSelect={select}
    view={view} onView={setView} learn={learn} onLearn={() => { setLearn(v => { writeLearn(!v); return !v; }); }}
    tourStep={tourStep} onTour={() => setTourStep(0)} onTourNext={() => setTourStep(s => (s + 1 < TOUR.length ? s + 1 : null))} onTourSkip={() => setTourStep(null)}
    ctx={ctx} viewed={viewed} onSync={sync} syncing={syncing} syncMsg={syncMsg}
    performance={{data: analytics, error: anaError, period, onPeriod: setPeriod, trades: trades?.items || [], tradesRange: range, oneR, holidays: config?.calendar?.holidays || null}}
    onImported={loadTrades}
    positionsNotice={positionsNotice}
    errors={{positions: demoView.empty || positions.error, trades: tradesError}}
    demo={Boolean(demoView.label)} />;
}
