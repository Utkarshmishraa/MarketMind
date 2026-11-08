'use client';
// T-1402 (T-1394 spec 6.3; owner froze the one layout 22 Oct ~20:50): Trades on the one-layout template.
// Container = hooks/usePersonalTrades (React Query, T-1227) -> page-model.js + trades-kpis.jsx (mappers) -> PageLayout.
//   Today (T-2507 C, design 8.2): KPI strip (Net today, Open P&L, Won / lost, Profit given back, Rules broken by name) ·
//            list column (Needs you; Open with "₹x to stop", square-off and days to expiry; Carried; Closed today; ?sort=risk
//            orders by the money at risk) with Sync now and the two red chips, Alerts on your trades, and the footer
//            (Fills synced HH:MM, live prices, the check against Kite folded) · the selected trade's head and cards.
//   History: its own KPIs (Net this period, Win rate, Average win / loss, Worst day, Trades) · list column (the range)
//            · the selected trade's cards, or Performance, or Journal and evening notes (#evening-notes).
// The money at risk per trade is lib/open-risk.js tradeRisk (its total is the header's); cash is the Desk's Size card.
// Reads the Trade Tracker personal payloads only; computes no risk of its own.
// Decision support only: nothing here places, modifies or cancels an order.
import {useEffect, useMemo, useRef, useState} from 'react';
import {useSearchParams} from 'next/navigation';
import {defaultRange, fmtInt, isNum, kiteDisplayName} from '@/lib/personal-trades';
import {exactMoney, fixed} from '@/lib/ui-core/money.js';
import {byRiskAtStop} from '@/lib/open-risk';
import {markRefreshed, useMiaRefresh} from '@/lib/mia-refresh';
import {istDateWeekday} from '@/lib/ist-format';
import {useTestMode} from '@/hooks/useTestMode';
import {usePersonalActions, usePersonalTrades} from '@/hooks/usePersonalTrades';
import {PageLayout, useGridCols} from '@/components/ui';
import {SideNav, sideActive} from '@/components/ui/SideNav';   // Part 9: the one left menu
import SideSection from '@/components/ui/SideSection';
import {useFold} from '@/components/ui/use-viewer-prefs';
import {newestTime, readSeen, writeSeen} from '@/lib/ui-core/viewer-prefs.js';
import {readLearn} from '@/components/shell/learn';
import {useNow} from '../ui/use-now';
import {useMonitorFeed} from '../alerts-global/monitor-feed';
import {needsYouTier, tradeAlertLines} from '@/lib/alert-view';   // T-2592: the one alert view-model
import {plainLabel} from '@/lib/ui-core/plain-words.js';
import {
  ageText, closedSummary, isHoldingsSale, istDay, istHM, istHMS, matchesFilter, openedWords, readPlan, rowView, UNAVAILABLE,
  figuresDay,
  closedLaneEmpty,
  closedLaneTitle,
} from './model';
import {personalLanes, personalPositions, personalScreen} from './page-model';
import {historyKpis, ruleCounts, tradesKpis} from './trades-kpis';
import {byUrgency, orderSections, urgencyOf} from '@/lib/urgency';
import {layoutPhase} from '@/lib/poll-cadence';
import {useShellSession} from '@/lib/shell-session';
import {glossaryFor} from '@/lib/glossary';
import {EVENING_NOTES_ANCHOR} from './evening-notes';
import {AtOpenLine, GiftReadLine, Tag, TradeHead, pendingTradeCards, tradeCards} from './TradeFile';
import KeepAdvisories from './KeepAdvisories';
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
  if (views?.error) return <ErrorState title="This view could not be loaded" onRetry={views.onRetry} detail={views.error} />;
  return children || <Loading label="Loading this view" />;
}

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

/** One list row: 2 lines (name + money; state + tags), an open row adds its levels as a third line. Nothing is cut: every part wraps. */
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
  if (v.card) return <OpenCard v={v} p={row.p} selected={selected} onClick={onClick} />;
  return <button type="button" className={`ui-side-item ${styles.lrow}`} {...sideActive(selected)} data-tier={v.chip.tier} data-urgency={urgencyOf(v.chip.tier)} onClick={onClick}
    data-testid="trade-row" data-row-kind={row.kind} title={[v.name, v.sub].filter(Boolean).join(' · ')}>
    <span className={styles.lname} data-quick-view="name">{v.name}</span>
    <LiveNumber className={styles.num} tone={tone(v.metricValue)} value={v.metric} />
    <span className={styles.lsub}>{v.sub}</span>
    <span className={styles.ltags}>{v.product ? <Tag tier="info">{v.product}</Tag> : null}{ready ? <Tag tier="ok">REVIEW READY</Tag> : null}<Tag tier={v.chip.tier}>{v.chip.word}</Tag></span>
  </button>;
}

/** Owner 5 Nov 2026 02:00-02:08: an open leg's card, glance-and-pick (model.js openCardView): name, its one urgency chip
 * under it (T-3185: side by side the name took three lines and the chip was cut),
 * the P&L (largest) and the price now, the stop line, the expected open when valued, and chips only when they matter. */
function OpenCard({v, p, selected, onClick}) {
  const c = v.card;
  return <button type="button" className={`ui-side-item ${styles.lrow} ${styles.ocard}`} {...sideActive(selected)} data-tier={v.chip.tier} data-urgency={urgencyOf(v.chip.tier)} onClick={onClick}
    data-testid="trade-row" data-row-kind="open" title={v.title}>
    <span className={styles.ohead}>
      <span className={styles.lname} data-quick-view="name">{v.name}</span>
      {c.urgent ? <span data-testid="card-urgent" title={c.urgent.title || undefined}><Tag tier={c.urgent.tier}>{c.urgent.word}</Tag></span> : null}
    </span>
    <span className={styles.omoney}>
      <LiveNumber className={`${styles.num} ${styles.opnl}`} tone={tone(v.metricValue)} value={v.metric} />
      {c.pnl ? <span className={styles.onow} data-testid="card-pnl-estimate" title={c.pnl.title}>{c.pnl.text}</span> : null}
      {c.booked ? <span className={styles.onow} data-testid="card-booked" title="Money from lots already sold; not in the open figure">{c.booked}</span> : null}
      <span className={`${styles.num} ${styles.onow}`} data-testid="card-now" data-stale={c.now.stale || undefined} title={c.now.title}>Now {c.now.text}</span>
    </span>
    {/* T-3194: the position's one state line; every event behind it stays in the trade's Events */}
    {c.stateLine ? <span className={styles.onow} data-testid="card-state-line">{c.stateLine}</span> : null}
    <span className={styles.oline} data-testid="card-stop">
      <span data-tone={c.stop.tone} title={c.stop.title}>{c.stop.text}</span>
      {c.risk ? <span data-testid="card-risk" data-tone={c.risk.tone} title={c.risk.title}> · {c.risk.text}</span> : null}
    </span>
    {c.atOpen?.valued ? <span className={styles.oopen} data-testid="card-at-open" data-tone={c.atOpen.tone} title={c.atOpen.title}>{c.atOpen.text}</span> : null}
    {/* T-3217: the leg's GIFT NIFTY read of the next open in few words; the sentence is the tooltip */}
    {c.gift ? <span className={styles.oline} data-testid="card-gift-read" data-effect={c.gift.effect} title={c.gift.text}>{c.gift.short}</span> : null}
    {c.chips.length || p.carried ? <span className={styles.ochips}>
      {c.chips.map(ch => <span key={ch.key} data-testid={`card-chip-${ch.key}`} title={ch.title}><Tag tier={ch.tier}>{ch.text}</Tag></span>)}
      {p.carried ? <span data-testid="card-chip-carried" title={openedWords(p) || 'carried from an earlier session'}><Tag tier="info">carried</Tag></span> : null}
    </span> : null}
  </button>;
}

// T-2114 (owner 28-29 Oct): every list section folds (the shared FoldHead), remembered per viewer (scope "trades", the
// section's testid); folded it shows its count and the newest trade's time (opened, or closed for a closed one)
const rowTime = row => row.p?.exit_at || row.p?.closed_at || row.p?.opened_at || row.p?.entry_at || null;
function Section({title, rows, ctx, selectedId, onSelect, viewed, testid, empty}) {
  const [open, toggle] = useFold('trades', testid, true);
  // T-3266: the one left-menu section (components/ui/SideSection), shared with the Desk and Charts
  return <SideSection title={title} open={open} onToggle={toggle} testid={testid} rowsId={`${testid}-rows`} count={rows.length}
    newest={newestTime(rows.map(rowTime))}>
    {rows.map(row => <Row key={row.id} row={row} ctx={ctx} selected={selectedId === row.id} onSelect={onSelect} viewed={viewed} />)}
    {!rows.length && empty ? <EmptyState {...empty} /> : null}
  </SideSection>;
}

/** T-2507 C (design 8.2): the list's footer, information last: "Fills synced HH:MM" (its age and STALE state), the live
 * prices line, DEMO, and the check against Kite folded (Kite's own figures beside MIA's trade legs, by contract). */
function ListFooter({strip, demo, positionsError, reconcile, breakdown}) {
  const afterClose = Boolean(strip.marketClosed);
  const syncLabel = strip.lastSync
    ? (afterClose ? `Fills synced ${istHM(strip.lastSync)} · market closed` : `${strip.stale ? 'STALE · ' : ''}Fills synced ${istHMS(strip.lastSync)} (${ageText(strip.age)})`)
    : `Kite fills: ${positionsError ? UNAVAILABLE : 'not synced yet'}`;
  const syncTitle = [afterClose ? strip.marketTitle : '', strip.ageTitle || (strip.lastSync ? `Last successful Kite read ${istHMS(strip.lastSync)} IST.` : syncLabel)].filter(Boolean).join(' ');
  const tone = reconcile?.state === 'match' ? 'ok' : ['unavailable', 'mismatch'].includes(reconcile?.state) || !reconcile ? 'act' : undefined;
  return <footer className={styles.listFoot} data-testid="pt-footer">
    <span className={styles.dim} data-testid="fills-sync" data-market={afterClose ? 'closed' : undefined} data-tone={strip.stale && !afterClose ? 'act' : undefined} title={syncTitle}>{syncLabel}</span>
    {strip.pricesRead && afterClose ? <span className={styles.dim} data-testid="prices-read">{strip.pricesRead}</span> : null}
    {strip.livePrices && !afterClose ? <span className={styles.dim} data-testid="live-prices" data-tone={strip.livePrices.delayed || strip.livePrices.stale ? 'act' : undefined} title={strip.livePrices.title || strip.livePrices.text}>{strip.livePrices.text}</span> : null}
    {demo ? <span className={styles.demo}>DEMO DATA</span> : null}
    <details className={styles.breakdown} data-testid="reconcile-breakdown">
      <summary data-testid="reconcile-state" data-state={reconcile?.state || 'unavailable'} data-tone={tone}
        title={reconcile?.short ? `${reconcile.text}. ${reconcile.title}` : reconcile?.title || 'Kite positions not read yet.'}>Check against Kite: {reconcile?.short?.replace(/^Reconcile: /, '') || UNAVAILABLE}</summary>
      <p>{breakdown?.note || reconcile?.title || 'Kite positions not read yet.'}</p>
      <div className={styles.breakdownScroll}><table aria-label="Kite versus your trade record by contract"><thead><tr><th>Contract</th><th>Kite</th><th>Your trade record legs (oldest lots sold first)</th><th>Difference</th></tr></thead>
        <tbody>{(breakdown?.rows || []).map(row => <tr key={row.symbol} data-contract={row.symbol}>
          <th scope="row">{row.name || row.symbol}</th>
          <td>{row.kite || row.symbol === 'Unallocated day P&L' ? exactMoney(row.kitePnl, {sign: true}) : 'not returned'}{row.kite ? <small> Qty {row.kite.qty ?? 'unknown'} · Avg {row.kite.avg == null ? 'not reported' : fixed(row.kite.avg)}</small> : null}</td>
          <td>{exactMoney(row.miaPnl, {sign: true})}<ul>{row.legs.map((leg, index) => <li key={leg.id ?? index}>{leg.state} leg {index + 1}: qty {leg.qty ?? 'unknown'} · avg {leg.avg == null ? 'unknown' : fixed(leg.avg)} · {leg.pnl === null ? 'P&L unknown' : exactMoney(leg.pnl, {sign: true})}</li>)}</ul><p>{row.explanation}</p></td>
          <td>{exactMoney(row.difference, {sign: true})}</td>
        </tr>)}</tbody>
        <tfoot><tr><th>Total</th><td>{breakdown?.kiteTotal == null ? 'unavailable' : exactMoney(breakdown.kiteTotal, {sign: true})}</td><td>{breakdown?.miaTotal == null ? 'unavailable' : exactMoney(breakdown.miaTotal, {sign: true})}</td><td>{breakdown?.difference == null ? 'unavailable' : exactMoney(breakdown.difference, {sign: true})}</td></tr></tfoot>
      </table></div>
    </details>
  </footer>;
}

// T-2592: the Trades name and word formats of the alert lines (lib/alert-view.js tradeAlertLines applies the rule)
const TRADE_ALERT_WORDS = {nameOf: tradingsymbol => kiteDisplayName({tradingsymbol}), wordOf: plainLabel};
/** T-1184: today's alerts on your own trades (moved off the Desk). The shell's one alerts feed; acknowledge in the Alert box. */
function TradeAlerts({now}) {
  const feed = useMonitorFeed();
  const v = tradeAlertLines(feed, now, TRADE_ALERT_WORDS);
  return <section className={styles.alerts} aria-label="Alerts on your trades" data-testid="pt-alerts" data-state={v.state}>
    <h3 className={styles.laneHead}>Alerts on your trades</h3>
    {v.state === 'loading' ? <p className={styles.dim}>Reading alerts…</p>
      // T-2560: the alerts are the header's one feed (no read of this card's own to retry): the header's next read refills it
      : v.state === 'unavailable' ? <ErrorState what="the alerts on your trades" message='The header reads them again on its next refresh. Never read this as "no alert".'
        lastGood={feed?.at ?? null} detail={v.reason} />
        : !v.rows.length ? <div data-testid="pt-alerts-empty"><EmptyState {...TRADE_ALERTS_EMPTY} /></div>
          : <ul className={styles.alertList}>{v.rows.map(r => <li key={r.id} data-testid="pt-alert" data-tone={r.tone}>
            <span className="num">{r.time}</span><strong>{r.name}</strong><span>{r.what}</span></li>)}</ul>}
    {v.more ? <p className={styles.dim}>+{v.more} earlier today</p> : null}
    {v.reason && v.state === 'ok' ? <p className={styles.dim}>{v.reason}</p> : null}
    <p className={styles.dim}>Acknowledge in the Alert box at the top. Alerts about the ideas stay on the Desk.</p>
  </section>;
}

// T-1098: the list's empty states are the shared EmptyState (waiting / nothing today); its session words come from the
// shell's session/mode answer. No Kite fills read yet = waiting for them, never "no positions".
const closedEmpty = view => ({state: 'none', title: closedLaneEmpty(view), reason: 'A trade shows here once Kite reports its exit fill.', today: true});
// T-2543: the alerts card's honest empty (what is missing, why, when it fills; the session words from the shell)
const TRADE_ALERTS_EMPTY = {state: 'none', title: 'No alert on your trades today',
  reason: 'An alert shows here when an open trade nears its stop or target, or its exit time comes.', today: true};
const openEmpty = strip => (strip?.lastSync ? {state: 'none', title: 'No open positions', reason: 'Kite reports nothing open right now.', today: true}
  : {state: 'waiting', what: 'your Kite positions', reason: 'Your trade record has not read Kite fills yet.'});

/** Today's list (owner 5 Nov 02:08: "Needs you, open and carried... all are same"): ONE "Open" list, act-now first (stop
 * reached, time exit, no stop, expires today, plan exit, early exit, target hit: the card's one urgency chip says why),
 * then the rest by the money at risk at the stop (lib/open-risk.js byRiskAtStop); a carried leg is a chip on its card.
 * ?sort=risk (the header total's link) orders the whole list by the money at risk. Closed today stays its own group. */
export function todaySections(lanes, ctx, {sortByRisk = false} = {}) {
  const urgent = r => needsYouTier(rowView(r, ctx).chip.tier);   // a critical or action chip (lib/alert-view.js)
  const open = sortByRisk ? byRiskAtStop(lanes.open, r => r.p)
    : [...riskFirst(lanes.open.filter(urgent), ctx), ...byRiskAtStop(lanes.open.filter(r => !urgent(r)), r => r.p)];
  return {open, closedToday: lanes.closedToday};
}

/** The list column of Today or History. */
function TradesList(props) {
  const {tab, lanes, filter, onFilter, range, onRange, selectedId, onSelect, ctx, viewed, strip, demo, errors, positionsNotice, onSync, syncing, syncMsg, loading, execPattern, sortByRisk, reads} = props;
  const pick = list => list.filter(r => matchesFilter(r, filter, ctx));
  const rule = ruleCounts(lanes, ctx, tab), counts = {broken: rule.broken, nostop: rule.noStop};   // T-2395: the rows this tab lists
  const earlierSum = closedSummary(pick(lanes.earlier));
  const sel = {ctx, selectedId, onSelect, viewed};
  const phase = layoutPhase(useShellSession());
  const s = todaySections({open: pick(lanes.open), closedToday: pick(lanes.closedToday)}, ctx, {sortByRisk});
  const sections = {
    open: <Section key="open" title={sortByRisk ? 'Open · most at risk first' : 'Open'} testid="lane-open" rows={s.open} {...sel}
      empty={!errors.positions && !positionsNotice ? openEmpty(strip) : null} />,
    closedToday: <Section key="closedToday" title={closedLaneTitle(strip?.view)} testid="lane-closed-today" rows={s.closedToday} {...sel} empty={closedEmpty(strip?.view)} />,
  };
  // T-1474: after Needs you, the sections in the phase order of core/config/ui/order.json (T-2196: your open trades lead)
  const todayOrder = orderSections('trades', phase, () => 'info');
  return <SideNav label="Trades list" testid="pt-list">
    {/* one fixed line (CLS 0): Sync now and the two red chips */}
    <div className={styles.lhead} role="group" aria-label="Status and filters" data-testid="pt-status" data-fixed-height="">
      <div className={`${styles.lline} ${styles.lactions}`}>
        <button type="button" className={styles.pill} onClick={onSync} disabled={syncing} data-control="sync" title="Ask MarketMind to read your Kite fills now">{syncing ? 'Syncing…' : 'Sync now'}</button>
        {RED_CHIPS.map(([k, label]) => <button key={k} type="button" className={styles.chip} data-tone="crit" data-filter={k} aria-pressed={filter === k}
          onClick={() => onFilter(filter === k ? 'all' : k)}>{label} {counts[k]}</button>)}
      </div>
    </div>
    {syncMsg ? <p className={styles.dim} role="status">{syncMsg}</p> : null}
    {positionsNotice ? <p className={styles.crit} role="alert" data-testid="positions-sync-warning">{positionsNotice}</p> : null}
    {/* T-2560: each failed read says what in words, its last good time and a Retry of that read only; the raw error is in Details */}
    {errors.positions ? <ErrorState what="your positions" message="Showing the last rows read, if any." lastGood={reads?.positions?.at ?? null}
      onRetry={reads?.positions?.reload} detail={errors.positions} /> : null}
    {errors.trades ? <ErrorState what="your closed trades" lastGood={reads?.trades?.at ?? null} onRetry={reads?.trades?.reload} detail={errors.trades} /> : null}
    {tab === 'today' ? <>
      {/* T-2604: on a phone the loading line holds the screen (styles.listLoading): the arriving list moves nothing in view */}
      {loading ? <p className={`${styles.empty} ${styles.listLoading}`} aria-busy="true" data-testid="personal-list-skeleton">Reading your trades…</p> : <>
      {/* T-2764: the book's expected change at the GIFT NIFTY implied open (the Tracker's at_open; RESEARCH, advisory) */}
      <AtOpenLine a={ctx.atOpen} testId="at-open-total" total />
      {/* T-3217: the GIFT NIFTY read of the next open, its held-back record and time (a planning read; stale says so) */}
      <GiftReadLine g={ctx.atOpen?.gift_read} testId="book-gift-read" />
      {/* T-2691: advisory lines (give-back from today's best, re-entry after a losing exit); words only, never a block */}
      <KeepAdvisories day={ctx.day} />
      <div data-testid="pt-today-sections" data-phase={phase}>
        {todayOrder.map(id => sections[id])}
      </div>
      {/* T-1184: drawn with the lanes, so its answer arriving (or growing) moves nothing (CLS 0, T-1402) */}
      <TradeAlerts now={ctx.now} />
      <a className={styles.fold} href="/personal-trades?tab=history" data-testid="history-link">▸ Earlier trades, results and journal: History ({fmtInt(lanes.earlier.length)})</a>
      </>}
    </> : loading ? <p className={`${styles.empty} ${styles.listLoading}`} aria-busy="true" data-testid="personal-list-skeleton">Reading your trades…</p> : <>
      <div className={styles.range} data-testid="range">
        <span title="Earlier trades in this range">Range {rangeDay(range?.from)} – {rangeDay(range?.to)}</span>
        <label>From <input type="date" value={range?.from || ''} max={range?.to || undefined} onChange={e => onRange({...range, from: e.target.value})} /></label>
        <label>To <input type="date" value={range?.to || ''} min={range?.from || undefined} onChange={e => onRange({...range, to: e.target.value})} /></label>
      </div>
      {execPattern ? <p className={styles.note} data-testid="exec-patterns" title={execPattern.title}>Range · {execPattern.text}</p> : null}
      <Section title={closedLaneTitle(strip?.view)} testid="lane-closed-today" rows={pick(lanes.closedToday)} {...sel} empty={errors.trades ? null : closedEmpty(strip?.view)} />
      <div className="ui-side-head"><span className="ui-side-title">Earlier · range</span><span className={`ui-side-count ${styles.num}`} data-tone={tone(earlierSum.net)} title={earlierSum.title}>{earlierSum.text}</span></div>
      {pick(lanes.earlier).map(row => <Row key={row.id} row={row} ctx={ctx} selected={selectedId === row.id} onSelect={onSelect} viewed={viewed} />)}
      {!lanes.earlier.length && !errors.trades ? <EmptyState title="No earlier trades in this range" reason="A day with no rows had no trades recorded; it is not a zero result. Widen the range to see older trades." /> : null}
    </>}
    <ListFooter strip={strip} demo={demo} positionsError={errors.positions} reconcile={ctx.kite} breakdown={ctx.kiteBreakdown} />
  </SideNav>;
}

const HISTORY_VIEWS = [['trade', 'Selected trade'], ['performance', 'Performance'], ['journal', 'Journal and evening notes']];

/** Pure render of the page (tests use it with simulated payloads). */
export function PersonalTradesView(props) {
  const {tab = 'today', lanes, selectedId, ctx, view = 'trade', onView, performance, onImport, onImported, historyViews = null} = props;
  const {Performance, JournalView} = historyViews || {};
  const rows = [...lanes.open, ...lanes.closedToday, ...lanes.earlier];
  const selected = rows.find(r => r.id === selectedId) || null;
  // T-1472: the grid's column count (beside the list) sizes the Targets & stop card: 2 rows in 2 columns, 3 in 3
  const gridCols = useGridCols(true);
  const pending = Boolean(props.loading) && !selected;   // T-2559: the trade's cards with titles and skeletons while read
  const cards = useMemo(() => (pending ? pendingTradeCards() : tradeCards(selected, {...ctx, gridCols, tradeFileError: props.tradeFileError, tradeFileRetry: props.tradeFileRetry})),
    [pending, selected, ctx, gridCols, props.tradeFileError, props.tradeFileRetry]);
  const glossary = <section data-testid="pt-glossary"><h3>Words on this page</h3><dl>{glossaryFor('trades').map(g => <div key={g.id}><dt>{g.term}</dt><dd>{g.text}</dd></div>)}</dl></section>;
  const withGlossary = cards.map(c => (c.id === 'basis' ? {...c, detail: <>{c.detail}{glossary}</>} : c));
  const showTrade = tab === 'today' || view === 'trade';
  // T-3177: off-market and before the open the figures are the last session's: the header names it, never "Today"
  const pageLabel = `Trades · ${tab !== 'today' ? 'History' : figuresDay(ctx?.strip?.view)}`;
  const top = <>
    {tab === 'history' ? <div className={styles.viewTop} role="group" aria-label="History view" data-testid="history-views">
      {HISTORY_VIEWS.map(([k, label]) => <button key={k} type="button" aria-pressed={view === k} onClick={() => onView?.(k)}>{label}</button>)}
    </div> : null}
    {showTrade ? <TradeHead key={selected?.id || 'none'} row={selected} ctx={ctx} /> : null}
  </>;
  // owner 5 Nov 03:08: every element here has its own tooltip (CardGuide adds no generic glossary text; the page's
  // words are the "How the money is counted" card's glossary)
  return <main className={styles.scope} data-testid="pt-page" data-tab={tab} data-view={showTrade ? 'trades' : view} data-own-tooltip="true">
    <h1 className="ui-sr">{pageLabel}</h1>
    <PageLayout label={pageLabel} kpis={props.kpis} list={<TradesList {...props} tab={tab} />} top={top}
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
  const [range, setRange] = useState(() => defaultRange(Date.now(), config?.schedule?.session_days));
  const sortByRisk = params?.get('sort') === 'risk';
  const [selectedId, setSelectedId] = useState(null);
  const [picked, setPicked] = useState(false);   // true once the user (or a ?trade= link) chose a row
  // owner 2 Nov: the trades opened today survive a reload (REVIEW READY no longer comes back on every closed trade)
  const seenStore = () => { try { return typeof window === 'undefined' ? null : window.localStorage; } catch { return null; } };
  const [viewed, setViewed] = useState(() => readSeen(seenStore(), 'trades-review', istDay(new Date())));
  const [learn, setLearn] = useState(false);   // the shell's Learn mode (header ? menu), read once on mount
  useEffect(() => setLearn(readLearn()), []);
  const [period, setPeriod] = useState('month');
  const [syncMsg, setSyncMsg] = useState('');
  // risk-day feeds "Losses in a row"; analytics only on History › Performance
  const plan = readPlan({view: tab === 'history' && view === 'performance' ? 'performance' : 'trades'});

  const reads = usePersonalTrades({plan, range, period, selectedId});
  const {positions, live, kitePositions, trades, analytics, trade} = reads;
  const acts = usePersonalActions();
  const historyViews = useHistoryViews(tab === 'history');
  useMiaRefresh(() => {
    Promise.all([positions.reload(), trades.reload(), plan.analytics ? analytics.reload() : null]).then(() => markRefreshed());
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
  const screen = personalScreen({base, positions, live, kitePositions, trades, config, now});
  const feed = useMonitorFeed();   // T-2513: the shell's alerts feed (the selected trade's evidence and "Track with this plan")
  const ctx = {kiteBreakdown: screen.kiteBreakdown, config, now, day: base.posData?.day, priceQuote: base.posData?.quote, atOpen: base.posData?.at_open, learn, strip: screen.strip, kite: screen.kite,
    onSetPlan: acts.setPlan, onAdoptPlan: acts.adoptPlan, feed};
  const shellSession = useShellSession();
  const kpis = tab === 'history' ? historyKpis({lanes, ctx, range, loading: trades.loading && !trades.data, error: screen.errors.trades})
    : tradesKpis({day: base.posData?.day, strip: screen.strip, lanes, ctx, loading: positions.loading, error: screen.errors.positions,
      staleAfterS: config?.staleSeconds || 60, session: shellSession});

  // until the user picks a row, the open trade with the most money at risk is selected on Today (else the first closed row); on History the
  // newest closed trade. A row the user chose is never replaced.
  useEffect(() => {
    if (picked) return;
    const first = tab === 'today' ? riskFirst(lanes.open, ctx)[0] || lanes.closedToday[0] || null : lanes.closedToday[0] || lanes.earlier[0] || null;
    if (first && first.id !== selectedId) setSelectedId(first.id);
  }, [lanes, selectedId, picked, tab]);
  const select = id => { setSelectedId(id); setPicked(true); setView('trade'); setViewed(v => { const next = new Set(v).add(id); writeSeen(seenStore(), 'trades-review', istDay(new Date()), next); return next; }); };

  async function sync() {
    setSyncMsg('');
    try { const r = await acts.sync(); setSyncMsg(`Sync ${r?.status || 'requested'}`); }
    catch (e) { setSyncMsg(`Sync: ${e?.message || 'failed'}`); }
  }

  return <PersonalTradesView tab={tab} kpis={kpis}
    strip={screen.strip} now={now} loading={positions.loading || (trades.loading && !trades.error)}
    lanes={lanes} sortByRisk={sortByRisk} filter={filter} onFilter={setFilter} range={range} onRange={setRange} selectedId={selectedId} onSelect={select}
    view={view} onView={setView} ctx={ctx} viewed={viewed} onSync={sync} syncing={acts.syncing} syncMsg={syncMsg}
    performance={{data: analytics.data, error: analytics.error, at: analytics.at, onRetry: analytics.reload, period, onPeriod: setPeriod, trades: trades.data?.items || [], tradesRange: range, schedule: config?.schedule || null}}
    onImport={acts.importTradebook}
    historyViews={historyViews}
    execPattern={screen.execPattern}
    tradeFileError={trade.error}
    tradeFileRetry={trade.reload}
    reads={{positions: {at: positions.at, reload: positions.reload}, trades: {at: trades.at, reload: trades.reload}}}
    positionsNotice={screen.positionsNotice}
    errors={screen.errors}
    demo={screen.demo} />;
}
