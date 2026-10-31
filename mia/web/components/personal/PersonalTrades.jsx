'use client';
// T-1402 (T-1394 spec 6.3; owner froze the one layout 22 Oct ~20:50): Trades on the one-layout template.
// Container = hooks/usePersonalTrades (React Query, T-1227) -> page-model.js + trades-kpis.jsx (mappers) -> PageLayout.
//   Today:   KPI strip (Net today, Won / lost, Open now, Rule broken, Given back, Losses in a row) · list column (Open now,
//            money at risk first; Open · carried; Closed today) with the two red chips (Rule broken, No stop), Sync now,
//            the fills / live-prices / Kite reconcile pills · the selected trade's head and cards (TradeFile tradeCards).
//   History: the same KPIs · list column (Closed today, Earlier in the date range) · the selected trade's cards, or the
//            Performance view, or Journal and import (one switch over the main column).
// Open risk at the stops is NOT on this page (one place: the Market panel); Kite cash is on Trades › Holdings.
// Reads the Trade Tracker personal payloads and GET /api/orchestrator/risk-day (T-400) only; computes no risk of its own.
// Decision support only: nothing here places, modifies or cancels an order.
import {useEffect, useMemo, useRef, useState} from 'react';
import {useSearchParams} from 'next/navigation';
import {defaultRange, fmtInt, fmtRupees, isNum} from '@/lib/personal-trades';
import {markRefreshed, useMiaRefresh} from '@/lib/mia-refresh';
import {istDateWeekday} from '@/lib/ist-format';
import {useTestMode} from '@/hooks/useTestMode';
import {usePersonalActions, usePersonalTrades} from '@/hooks/usePersonalTrades';
import {PageLayout, useGridCols} from '@/components/ui';
import FoldHead from '@/components/ui/FoldHead';
import {useFold} from '@/components/ui/use-viewer-prefs';
import {newestTime} from '@/lib/ui-core/viewer-prefs.js';
import {useDismiss} from '@/components/ui/Popover';
import {readLearn} from '@/components/shell/teaching';
import {useNow} from '../ui/use-now';
import {useMonitorFeed} from '../alerts-global/monitor-feed';
import {tradeAlertsView} from './trade-alerts';
import {
  ageText, closedSummary, isHoldingsSale, istDay, istHM, istHMS, matchesFilter, readPlan, rowView, UNAVAILABLE,
} from './model';
import {personalLanes, personalPositions, personalScreen} from './page-model';
import {ruleCounts, tradesKpis} from './trades-kpis';
import {byUrgency, orderSections, urgencyOf} from '@/lib/urgency';
import {layoutPhase} from '@/lib/poll-cadence';
import {useShellSession} from '@/lib/shell-session';
import {GLOSSARY} from './teaching';
import {EVENING_NOTES_ANCHOR} from './evening-notes';
import {Tag, TradeHead, tradeCards} from './TradeFile';
import {useContractQuickView} from '@/components/chart/quick-view-context';
import styles from './PersonalTrades.module.css';
import Loading from '@/components/ui/Loading';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import {useOwnerTradesAccess} from '@/lib/use-shell-status';
import {PRIVATE_LINE} from '@/lib/owner-private.mjs';

// T-1655: History's Performance and Journal views are downloaded when the History tab opens, not with Today (the default
// tab). Fetched as soon as History shows (not on the view button), so a view button draws its view at once, as before.
function useHistoryViews(active) {
  const [views, setViews] = useState({Performance: null, JournalView: null, error: '', retry: 0});
  useEffect(() => {
    if (!active || views.Performance) return undefined;
    let on = true;
    Promise.all([import('./Performance'), import('./JournalView')]).then(
      ([p, j]) => { if (on) setViews(v => ({...v, Performance: p.default, JournalView: j.default, error: ''})); },
      e => { if (on) setViews(v => ({...v, error: e?.message || 'download failed'})); });   // shown with a Retry
    return () => { on = false; };
  }, [active, views.Performance, views.retry]);
  return {...views, onRetry: () => setViews(v => ({...v, error: '', retry: v.retry + 1}))};
}

function HistoryView({views, children}) {
  if (views?.error) return <ErrorState title="This view could not be loaded" message={views.error}
    action={<button type="button" onClick={views.onRetry}>Retry</button>} />;
  return children || <Loading label="Loading this view" />;
}
import {plainText} from '@/lib/plain-words';   // T-1473: glossary sources and notes in words

const rangeDay = d => (/^\d{4}-\d{2}-\d{2}$/.test(String(d || '')) ? istDateWeekday(`${d}T12:00:00+05:30`) : '—');
// the two red chips of the list (T-1361: the filter row keeps only these); "all" is no chip pressed
const RED_CHIPS = [['broken', 'Rule broken'], ['nostop', 'No stop']];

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

const tone = v => (!isNum(v) || Number(v) === 0 ? undefined : Number(v) > 0 ? 'up' : 'down');

/** Open rows with money at risk first: the chip tier (stop reached, no stop ...), then the biggest loss now. */
export function riskFirst(rows, ctx) {
  // T-1474: the one urgency scale (lib/urgency.js): act (stop reached, time exit) before watch before info; within a
  // level the biggest loss first
  // T-1928: each row's view is built once here (the sort used to rebuild two of them on every comparison)
  const views = new Map(rows.map(r => [r, rowView(r, ctx)]));
  const byMoney = [...rows].sort((a, b) => (Number(views.get(a).metricValue) || 0) - (Number(views.get(b).metricValue) || 0));
  return byUrgency(byMoney, r => urgencyOf(views.get(r).chip.tier));
}

/** One list row: 2 lines (name + money; state + tags), an open row adds its levels as a third line. */
function Row({row, ctx, selected, onSelect, viewed}) {
  const v = rowView(row, ctx);
  const ready = row.kind === 'closed' && !isHoldingsSale(row.p) && istDay(row.p.exit_at) === istDay(ctx.now) && !viewed?.has(row.id);
  const quick = useContractQuickView();
  // T-1475: a click on the contract name also opens its quick view (the row stays the one button; the trade file's
  // title is the keyboard path to the same view)
  const onClick = (event) => {
    onSelect(row.id);
    if (event.target?.closest?.('[data-quick-view]')) quick.open({...row.p, positionId: row.p.id, label: v.name});
  };
  return <button type="button" className={styles.lrow} aria-current={selected ? 'true' : undefined} data-tier={v.chip.tier} data-urgency={urgencyOf(v.chip.tier)} onClick={onClick}
    data-testid="trade-row" data-row-kind={row.kind} data-levels={v.levels ? 'true' : undefined} title={[v.name, v.sub, v.priceTitle, v.underlying?.title].filter(Boolean).join(' · ')}>
    <span className={styles.lname} data-quick-view="name">{v.name}</span>
    <LiveNumber className={styles.num} tone={tone(v.metricValue)} value={v.metric} />
    <span className={styles.lsub}>{v.sub}{v.underlying ? <span data-testid="row-underlying-spot" title={v.underlying.title}> · {v.underlying.listText}</span> : null}</span>
    <span className={styles.ltags}>{v.product ? <Tag tier="info">{v.product}</Tag> : null}{ready ? <Tag tier="ok">REVIEW READY</Tag> : null}<Tag tier={v.chip.tier}>{v.chip.word}</Tag></span>
    {v.levels ? <span className={styles.llevels} role="list" aria-label="Levels" data-testid="row-levels">
      {v.levels.map((l, i) => <span key={l.key} role="listitem" title={l.title}>{i ? ' · ' : ''}{l.label} {l.value}{l.secondary ? <span title={l.secondaryTitle}> ({l.secondary})</span> : null}</span>)}
    </span> : null}
  </button>;
}

// T-2114 (owner 28-29 Oct): every list section folds (the shared FoldHead), remembered per viewer (scope "trades", the
// section's testid); folded it shows its count and the newest trade's time (opened, or closed for a closed one)
const rowTime = row => row.p?.exit_at || row.p?.closed_at || row.p?.opened_at || row.p?.entry_at || null;
function Section({title, rows, ctx, selectedId, onSelect, viewed, testid, empty}) {
  const [open, toggle] = useFold('trades', testid, true);
  return <div role="group" aria-label={title} data-testid={testid} data-folded={open ? undefined : true}>
    <FoldHead open={open} onToggle={toggle} className={styles.sec} controls={`${testid}-rows`} count={rows.length} newest={open ? null : newestTime(rows.map(rowTime))}>
      <span>{title}</span>{open ? <span className={styles.num}>{rows.length}</span> : null}
    </FoldHead>
    {open ? <div id={`${testid}-rows`}>
      {rows.map(row => <Row key={row.id} row={row} ctx={ctx} selected={selectedId === row.id} onSelect={onSelect} viewed={viewed} />)}
      {!rows.length && empty ? <EmptyState {...empty} /> : null}
    </div> : null}
  </div>;
}

/** The Kite reconcile pill (opens Kite vs MIA by contract) first, then the fills sync and live-prices pills (their text
 * changes, so they come last and nothing after them moves), DEMO. */
function StatusPills({strip, demo, positionsError, reconcile, breakdown}) {
  const [expanded, setExpanded] = useState(false);
  const button = useRef(null), panel = useRef(null);
  const panelId = 'kite-reconcile-breakdown';
  useDismiss(expanded, () => setExpanded(false), [button, panel], button);   // the shared popover behaviour
  const afterClose = Boolean(strip.marketClosed);
  const syncLabel = strip.lastSync
    ? (afterClose ? `market closed · fills synced ${istHM(strip.lastSync)}` : `${strip.stale ? 'STALE · ' : ''}fills synced ${istHMS(strip.lastSync)} (${ageText(strip.age)})`)
    : `Kite fills: ${positionsError ? UNAVAILABLE : 'not synced yet'}`;
  const syncTitle = [afterClose ? strip.marketTitle : '', strip.ageTitle || (strip.lastSync ? `Last successful Kite read ${istHMS(strip.lastSync)} IST.` : syncLabel)].filter(Boolean).join(' ');
  return <>
    <button type="button" ref={button} aria-expanded={expanded} aria-controls={panelId} onClick={() => setExpanded(value => !value)} className={`${styles.pill} ${styles.reconcileButton}`} data-testid="reconcile-state" data-state={reconcile?.state || 'unavailable'} data-tone={reconcile?.state === 'match' ? 'ok' : ['unavailable', 'mismatch'].includes(reconcile?.state) || !reconcile ? 'act' : undefined}
      title={reconcile?.short ? `${reconcile.text}. ${reconcile.title}` : reconcile?.title || 'Kite positions not read yet.'}>{reconcile?.short || reconcile?.text || `Reconcile: ${UNAVAILABLE}`}</button>
    <span className={styles.pill} data-testid="fills-sync" data-market={afterClose ? 'closed' : undefined} data-tone={strip.stale && !afterClose ? 'act' : undefined} title={syncTitle}>{syncLabel}</span>
    {strip.livePrices && !afterClose ? <span className={styles.pill} data-testid="live-prices" data-tone={strip.livePrices.delayed || strip.livePrices.stale ? 'act' : undefined} title={strip.livePrices.title || strip.livePrices.text}>{strip.livePrices.text}</span> : null}
    {demo ? <span className={styles.demo}>DEMO DATA</span> : null}
    {expanded ? <section id={panelId} ref={panel} className={`${styles.reconcilePanel} ${styles.breakdown}`} aria-label="Kite versus MIA by contract" data-testid="reconcile-breakdown">
      <p>{breakdown?.note || reconcile?.title || 'Kite positions not read yet.'} Press Esc to close.</p>
      <table><thead><tr><th>Contract</th><th>Kite</th><th>MIA FIFO legs</th><th>Difference</th></tr></thead>
        <tbody>{(breakdown?.rows || []).map(row => <tr key={row.symbol} data-contract={row.symbol}>
          <th scope="row">{row.name || row.symbol}</th>
          <td>{row.kite || row.symbol === 'Unallocated day P&L' ? fmtRupees(row.kitePnl) : 'not returned'}{row.kite ? <small> Qty {row.kite.qty ?? 'unknown'} · Avg {row.kite.avg == null ? 'not reported' : row.kite.avg.toFixed(2)}</small> : null}</td>
          <td>{fmtRupees(row.miaPnl)}<ul>{row.legs.map((leg, index) => <li key={leg.id ?? index}>{leg.state} leg {index + 1}: qty {leg.qty ?? 'unknown'} · avg {leg.avg == null ? 'unknown' : leg.avg.toFixed(2)} · {leg.pnl === null ? 'P&L unknown' : fmtRupees(leg.pnl)}</li>)}</ul><p>{row.explanation}</p></td>
          <td>{fmtRupees(row.difference)}</td>
        </tr>)}</tbody>
        <tfoot><tr><th>Total</th><td>{breakdown?.kiteTotal == null ? 'unavailable' : fmtRupees(breakdown.kiteTotal)}</td><td>{breakdown?.miaTotal == null ? 'unavailable' : fmtRupees(breakdown.miaTotal)}</td><td>{breakdown?.difference == null ? 'unavailable' : fmtRupees(breakdown.difference)}</td></tr></tfoot>
      </table>
    </section> : null}
  </>;
}

/** T-1184: today's alerts on your own trades (moved off the Desk). The shell's one alerts feed; acknowledge in the Alert box. */
function TradeAlerts({now}) {
  const v = tradeAlertsView(useMonitorFeed(), now);
  return <section className={styles.alerts} aria-label="Alerts on your trades today" data-testid="pt-alerts" data-state={v.state}>
    <h3 className={styles.laneHead}>Alerts on your trades today</h3>
    {v.state === 'loading' ? <p className={styles.dim}>Reading alerts…</p>
      : v.state === 'unavailable' ? <p className={styles.crit} role="alert">Alerts on your trades: not available ({v.reason}). Never read this as "no alert".</p>
        : !v.rows.length ? <p className={styles.dim} data-testid="pt-alerts-empty">No alert on your trades today.</p>
          : <ul className={styles.alertList}>{v.rows.map(r => <li key={r.id} data-testid="pt-alert" data-tone={r.tone}>
            <span className="num">{r.time}</span><strong>{r.name}</strong><span>{r.what}</span></li>)}</ul>}
    {v.more ? <p className={styles.dim}>+{v.more} earlier today</p> : null}
    {v.reason && v.state === 'ok' ? <p className={styles.dim}>{v.reason}</p> : null}
    <p className={styles.dim}>Acknowledge in the Alert box at the top. Alerts about MIA&apos;s ideas stay on the Desk.</p>
  </section>;
}

// T-1098: the list's empty states are the shared EmptyState (waiting / nothing today); its session words come from the
// shell's session/mode answer. No Kite fills read yet = waiting for them, never "no positions".
const CLOSED_TODAY_EMPTY = {state: 'none', title: 'No trades closed today', today: true};
const openEmpty = strip => (strip?.lastSync ? {state: 'none', title: 'No open positions', reason: 'Kite reports nothing open right now.', today: true}
  : {state: 'waiting', what: 'your Kite positions', reason: 'The Trade Tracker has not read Kite fills yet.'});

/** The list column of Today or History. */
function TradesList(props) {
  const {tab, lanes, filter, onFilter, range, onRange, selectedId, onSelect, ctx, viewed, strip, demo, errors, positionsNotice, onSync, syncing, syncMsg, loading, execPattern} = props;
  const pick = list => list.filter(r => matchesFilter(r, filter, ctx));
  const rule = ruleCounts(lanes, ctx, tab), counts = {broken: rule.broken, nostop: rule.noStop};   // T-2395: the rows this tab lists
  const earlierSum = closedSummary(pick(lanes.earlier));
  const sel = {ctx, selectedId, onSelect, viewed};
  const phase = layoutPhase(useShellSession());
  // T-1474: Today's sections in the phase order of mia/config/ui/order.json (T-2196: your open trades always lead, lib/urgency ownTradesFirst); a
  // section holding an act row (stop reached) moves first whatever the phase
  const open = riskFirst(pick(lanes.open), ctx), carried = riskFirst(pick(lanes.carried), ctx);
  const actIn = {open, carried, closedToday: []};
  const sections = {
    open: <Section key="open" title="Open now · money at risk first" testid="lane-open" rows={open} {...sel}
      empty={!lanes.carried.length && !errors.positions && !positionsNotice ? openEmpty(strip) : null} />,
    carried: lanes.carried.length ? <Section key="carried" title="Open · carried" testid="lane-carried" rows={carried} {...sel} /> : null,
    closedToday: <Section key="closedToday" title="Closed today · newest first" testid="lane-closed-today" rows={pick(lanes.closedToday)} {...sel} empty={CLOSED_TODAY_EMPTY} />,
  };
  const todayOrder = orderSections('trades', phase, id => ((actIn[id] || []).some(r => urgencyOf(rowView(r, ctx).chip.tier) === 'act') ? 'act' : 'info'));
  return <>
    {/* two fixed lines (CLS 0): the actions and the two red chips, then the status pills (their text changes, ellipsis) */}
    <div className={styles.lhead} role="group" aria-label="Status and filters" data-testid="pt-status" data-fixed-height="">
      <div className={`${styles.lline} ${styles.lactions}`}>
        <button type="button" className={styles.pill} onClick={onSync} disabled={syncing} data-control="sync" title="Ask the Trade Tracker to read your Kite fills now">{syncing ? 'Syncing…' : 'Sync now'}</button>
        {RED_CHIPS.map(([k, label]) => <button key={k} type="button" className={styles.chip} data-tone="crit" data-filter={k} aria-pressed={filter === k}
          onClick={() => onFilter(filter === k ? 'all' : k)}>{label} {counts[k]}</button>)}
      </div>
      <div className={styles.lline}>
        <StatusPills strip={strip} demo={demo} positionsError={errors.positions} reconcile={ctx.kite} breakdown={ctx.kiteBreakdown} />
      </div>
    </div>
    {syncMsg ? <p className={styles.dim} role="status">{syncMsg}</p> : null}
    {positionsNotice ? <p className={styles.crit} role="alert" data-testid="positions-sync-warning">{positionsNotice}</p> : null}
    {errors.positions ? <p className={styles.crit} role="alert">Trade Tracker positions: {UNAVAILABLE} ({errors.positions}). Showing the last rows read, if any.</p> : null}
    {errors.trades ? <p className={styles.crit} role="alert">Closed trades: {UNAVAILABLE} ({errors.trades})</p> : null}
    {tab === 'today' ? <>
      {loading ? <p className={styles.empty} aria-busy="true" data-testid="personal-list-skeleton">Reading your trades…</p> : <>
      <div data-testid="pt-today-sections" data-phase={phase}>{todayOrder.map(id => sections[id])}</div>
      <a className={styles.fold} href="/personal-trades?tab=history" data-testid="history-link">▸ Earlier trades, performance and import: History ({fmtInt(lanes.earlier.length)})</a>
      {/* T-1184: last in the column and drawn with the lanes, so its answer arriving (or growing) moves nothing (CLS 0, T-1402) */}
      <TradeAlerts now={ctx.now} />
      </>}
    </> : loading ? <p className={styles.empty} aria-busy="true" data-testid="personal-list-skeleton">Reading your trades…</p> : <>
      <div className={styles.range} data-testid="range">
        <span title="Earlier trades in this range">Range {rangeDay(range?.from)} – {rangeDay(range?.to)}</span>
        <label>From <input type="date" value={range?.from || ''} max={range?.to || undefined} onChange={e => onRange({...range, from: e.target.value})} /></label>
        <label>To <input type="date" value={range?.to || ''} min={range?.from || undefined} onChange={e => onRange({...range, to: e.target.value})} /></label>
      </div>
      {execPattern ? <p className={styles.note} data-testid="exec-patterns" title={execPattern.title}>Range · {execPattern.text}</p> : null}
      <Section title="Closed today" testid="lane-closed-today" rows={pick(lanes.closedToday)} {...sel} />
      <div className={styles.sec}><span>Earlier · range</span><span className={styles.num} data-tone={tone(earlierSum.net)} title={earlierSum.title}>{earlierSum.text}</span></div>
      {pick(lanes.earlier).map(row => <Row key={row.id} row={row} ctx={ctx} selected={selectedId === row.id} onSelect={onSelect} viewed={viewed} />)}
      {!lanes.earlier.length && !errors.trades ? <EmptyState title="No earlier trades in this range" reason="A day with no rows had no trades recorded; it is not a zero result." /> : null}
    </>}
  </>;
}

const HISTORY_VIEWS = [['trade', 'Selected trade'], ['performance', 'Performance'], ['journal', 'Journal and evening notes']];

/** Pure render of the page (tests use it with simulated payloads). */
export function PersonalTradesView(props) {
  const {tab = 'today', lanes, selectedId, ctx, view = 'trade', onView, performance, onImport, onImported, historyViews = null} = props;
  const {Performance, JournalView} = historyViews || {};
  const rows = [...lanes.open, ...lanes.carried, ...lanes.closedToday, ...lanes.earlier];
  const selected = rows.find(r => r.id === selectedId) || null;
  // T-1472: the grid's column count (beside the list) sizes the Targets & stop card: 2 rows in 2 columns, 3 in 3
  const gridCols = useGridCols(true);
  const cards = useMemo(() => tradeCards(selected, {...ctx, gridCols, tradeFileError: props.tradeFileError}), [selected, ctx, gridCols, props.tradeFileError]);
  const glossary = <section data-testid="pt-glossary"><h3>Words on this page</h3><dl>{GLOSSARY.map(([term, what, why, src]) => <div key={term}><dt>{term}</dt><dd>{plainText(what)} {plainText(why)} <span className={styles.dim} title={plainText(src) !== src ? src : undefined}>{plainText(src)}</span></dd></div>)}</dl></section>;
  const withGlossary = cards.map(c => (c.id === 'basis' ? {...c, detail: <>{c.detail}{glossary}</>} : c));
  const showTrade = tab === 'today' || view === 'trade';
  const top = <>
    {tab === 'history' ? <div className={styles.viewTop} role="group" aria-label="History view" data-testid="history-views">
      {HISTORY_VIEWS.map(([k, label]) => <button key={k} type="button" aria-pressed={view === k} onClick={() => onView?.(k)}>{label}</button>)}
    </div> : null}
    {showTrade ? <TradeHead key={selected?.id || 'none'} row={selected} ctx={ctx} /> : null}
  </>;
  return <main className={styles.scope} data-testid="pt-page" data-tab={tab} data-view={showTrade ? 'trades' : view}>
    <h1 className="ui-sr">Trades · {tab === 'today' ? 'Today' : 'History'}</h1>
    <PageLayout label={`Trades · ${tab === 'today' ? 'Today' : 'History'}`} kpis={props.kpis} list={<TradesList {...props} tab={tab} />} top={top}
      cards={showTrade ? withGlossary : undefined}>
      {showTrade ? null : <div className={styles.viewBody} data-testid={`history-${view}`}>
        <HistoryView views={historyViews}>{view === 'performance' ? Performance && <Performance {...performance} ctx={ctx} />
          : JournalView && <JournalView onImport={onImport} onImported={onImported} schedule={ctx?.config?.schedule} />}</HistoryView>
      </div>}
    </PageLayout>
  </main>;
}

/** T-1981 (owner 26 Oct): anyone but the owner sees one plain line here, never the owner's trades or money (the server
 *  refuses those reads for them anyway: middleware.js, lib/owner-private.mjs). */
export default function PersonalTrades(props) {
  const access = useOwnerTradesAccess();
  if (access === 'owner') return <OwnerPersonalTrades {...props} />;
  return <main className={styles.scope} data-testid="personal-trades-private">
    {access === 'pending' ? <Loading label="Loading Trades" /> : <p className="ui-state" data-testid="owner-trades-private">{PRIVATE_LINE}</p>}
  </main>;
}

function OwnerPersonalTrades({config}) {
  const params = useSearchParams();
  const tab = params?.get('tab') === 'history' ? 'history' : 'today';
  const now = useNow() ?? Date.now();
  const [view, setView] = useState('trade');
  const [filter, setFilter] = useState('all');
  const [range, setRange] = useState(() => defaultRange());
  const [selectedId, setSelectedId] = useState(null);
  const [picked, setPicked] = useState(false);   // true once the user (or a ?trade= link) chose a row
  const [viewed, setViewed] = useState(() => new Set());
  const [learn, setLearn] = useState(false);   // the shell's Learn mode (header ? menu), read once on mount
  useEffect(() => setLearn(readLearn()), []);
  const [period, setPeriod] = useState('month');
  const [syncMsg, setSyncMsg] = useState('');
  // risk-day feeds "Losses in a row"; analytics only on History › Performance
  const plan = {...readPlan({view: tab === 'history' && view === 'performance' ? 'performance' : 'trades'}), riskDay: true};

  const reads = usePersonalTrades({plan, range, period, selectedId});
  const {positions, live, riskDay, kitePositions, trades, analytics, trade} = reads;
  const acts = usePersonalActions();
  const historyViews = useHistoryViews(tab === 'history');
  useMiaRefresh(() => {
    Promise.all([positions.reload(), trades.reload(), riskDay.reload(), plan.analytics ? analytics.reload() : null]).then(() => markRefreshed());
  });

  // T-2507 C: /personal-trades?tab=history#evening-notes (the Dashboard's evening recap link) opens the Journal at the notes
  useEffect(() => {
    if (tab !== 'history' || window.location.hash !== `#${EVENING_NOTES_ANCHOR}`) return;
    setView('journal');
  }, [tab]);
  useEffect(() => {
    if (view === 'journal' && historyViews.JournalView && window.location.hash === `#${EVENING_NOTES_ANCHOR}`) document.getElementById(EVENING_NOTES_ANCHOR)?.scrollIntoView?.();
  }, [view, historyViews.JournalView]);
  // deep link ?trade=<position_id> opens that trade's cards (shared id with the Tracker)
  useEffect(() => {
    const id = params?.get('trade');
    if (id) { setSelectedId(id); setPicked(true); }
  }, [params]);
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
  const {status: testStatus} = useTestMode();
  const base = useMemo(() => personalPositions({positions, live, testStatus}), [positions.data, live.data, testStatus]);   // eslint-disable-line react-hooks/exhaustive-deps
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const lanes = useMemo(() => personalLanes({posData: base.posData, trades: trades.data, now}), [base.posData, trades.data, today]);
  const screen = personalScreen({base, positions, live, riskDay, kitePositions, trades, config, now});
  const ctx = {kiteBreakdown: screen.kiteBreakdown, config, now, day: base.posData?.day, priceQuote: base.posData?.quote, learn, strip: screen.strip, kite: screen.kite,
    onSetPlan: acts.setPlan};
  const shellSession = useShellSession();
  const kpis = tradesKpis({day: base.posData?.day, strip: screen.strip, lanes, ctx, riskDay: riskDay.data, riskDayAt: riskDay.at, riskDayError: riskDay.error,
    loading: positions.loading, error: screen.errors.positions, staleAfterS: config?.staleSeconds || 60, session: shellSession});

  // until the user picks a row, the open trade with the most money at risk is selected on Today (else the first closed row); on History the
  // newest closed trade. A row the user chose is never replaced.
  useEffect(() => {
    if (picked) return;
    const first = tab === 'today' ? riskFirst([...lanes.open, ...lanes.carried], ctx)[0] || lanes.closedToday[0] || null : lanes.closedToday[0] || lanes.earlier[0] || null;
    if (first && first.id !== selectedId) setSelectedId(first.id);
  }, [lanes, selectedId, picked, tab]);
  const select = id => { setSelectedId(id); setPicked(true); setView('trade'); setViewed(v => new Set(v).add(id)); };

  async function sync() {
    setSyncMsg('');
    try { const r = await acts.sync(); setSyncMsg(`Sync ${r?.status || 'requested'}`); }
    catch (e) { setSyncMsg(`Sync: ${e?.message || 'failed'}`); }
  }

  return <PersonalTradesView tab={tab} kpis={kpis}
    strip={screen.strip} now={now} loading={positions.loading || (trades.loading && !trades.error)}
    lanes={lanes} filter={filter} onFilter={setFilter} range={range} onRange={setRange} selectedId={selectedId} onSelect={select}
    view={view} onView={setView} ctx={ctx} viewed={viewed} onSync={sync} syncing={acts.syncing} syncMsg={syncMsg}
    performance={{data: analytics.data, error: analytics.error, period, onPeriod: setPeriod, trades: trades.data?.items || [], tradesRange: range, schedule: config?.schedule || null}}
    onImport={acts.importTradebook}
    historyViews={historyViews}
    execPattern={screen.execPattern}
    tradeFileError={trade.error}
    positionsNotice={screen.positionsNotice}
    errors={screen.errors}
    demo={screen.demo} />;
}
