'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { backendFetch } from '@/lib/api-client';
import {
  DASH, PERSONAL_LABEL, aggregatePnlContract, dayBudgetLine, defaultRange, disciplineLine, fmtInt, fmtRupees, fmtTime, getPersonalAnalytics, getPersonalPositions, getPersonalTrades,
  kiteReadAge, personalPollMs, syncPersonal,
} from '@/lib/personal-trades';
import { defaultClosedOpen, readClosedOpen, writeClosedOpen } from './closed-preference';
import { markRefreshed, useMiaRefresh } from '@/lib/mia-refresh';
import PageHeader, {EmptyState} from '../ui/PageHeader';
import KpiStrip from './KpiStrip';
import Performance, { PERIODS } from './Performance';
import OpenPositionsTable from './OpenPositionsTable';
import ClosedTradesTable from './ClosedTradesTable';
import TradebookImport from './TradebookImport';
import ManualTradeJournal from '../ManualTradeJournal';
import styles from './PersonalTrades.module.css';

// The open-positions poll: 5 s while the session or a position is open, 15 s otherwise (personalPollMs); none while
// the tab is hidden, one read when it is shown again.
export function openSetKey(body) {
  // Closed trades and analytics are re-read when the open set or today's leg count changes (a fill opened, added to or
  // closed a leg), not only on mount (live 8 Oct 2026: a closed leg left the open table and did not reach the closed
  // table until the page was reloaded).
  const ids = (body?.items || []).map(p => `${p?.id}:${p?.quantity}`).sort().join(',');
  return `${ids}|${body?.day?.trades ?? ''}|${body?.day?.realised ?? ''}`;   // realised: a repaired leg's P&L arrived
}
const message = (e, fallback) => (e instanceof Error && e.message ? e.message : fallback);

// T-400 design 9.2 day header: realised net, open risk and the daily budget used, all from the Tracker's day.budget
// (information only, never a gate, D-006), plus the discipline facts. Nothing is computed here.
export function DayBudget({ day }) {
  const line = dayBudgetLine(day);
  const facts = disciplineLine(day);
  if (!line && !facts) return null;
  return <p className={styles.dayBudget} data-testid="day-budget" data-unavailable={line && line.startsWith('Daily budget: UNAVAILABLE') ? 'true' : undefined}
    title="From the Trade Tracker: daily budget = your daily_limit_r x 1R; used = realised net loss today + the open risk of each open leg to its current stop with all charges. Information only; nothing is blocked.">
    {line}{line && facts ? ' · ' : ''}{facts}
  </p>;
}

// The user's own Kite positions and closed trades (labelled "Personal trade"). Read-only towards the broker:
// the Trade Tracker reads Kite through Athena; this page never places, modifies or cancels an order.
export default function PersonalTrades() {
  const [positions, setPositions] = useState(null);
  const [posError, setPosError] = useState('');
  const [syncing, setSyncing] = useState(false);
  const [syncMsg, setSyncMsg] = useState('');
  const [range, setRange] = useState(() => defaultRange());
  const [trades, setTrades] = useState(null);
  const [tradeError, setTradeError] = useState('');
  const [period, setPeriod] = useState('month');
  const [closedOpen, setClosedOpen] = useState(false);
  const [analytics, setAnalytics] = useState(null);
  const [anaError, setAnaError] = useState('');

  const loadPositions = useCallback(async () => {
    try { setPositions(await getPersonalPositions(backendFetch)); setPosError(''); }
    catch (e) { setPosError(message(e, 'Open positions unavailable')); }
  }, []);

  const loadTrades = useCallback(async () => {
    if (range.from && range.to && range.from > range.to) { setTradeError('“From” must be on or before “To”.'); return; }
    try { setTrades(await getPersonalTrades(range, backendFetch)); setTradeError(''); }
    catch (e) { setTradeError(message(e, 'Closed trades unavailable')); }
  }, [range]);

  const loadAnalytics = useCallback(async () => {
    try { setAnalytics(await getPersonalAnalytics(period, backendFetch)); setAnaError(''); }
    catch (e) { setAnaError(message(e, 'Analytics unavailable')); }
  }, [period]);

  // Open positions are re-read quietly while the page is visible; the header's single refresh control ('mia-refresh')
  // re-reads everything on demand (6 Oct: no per-page refresh notice or button).
  useMiaRefresh(() => { Promise.all([loadPositions(), loadTrades(), loadAnalytics()]).then(() => markRefreshed()); });
  const pollMs = personalPollMs(positions);
  useEffect(() => {
    loadPositions();
    const tick = () => { if (document.visibilityState === 'visible') loadPositions(); };
    const timer = setInterval(tick, pollMs);
    document.addEventListener('visibilitychange', tick);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', tick); };
  }, [loadPositions, pollMs]);
  useEffect(() => { loadTrades(); }, [loadTrades]);
  useEffect(() => { loadAnalytics(); }, [loadAnalytics]);
  const setKey = positions ? openSetKey(positions) : null;
  const lastSetKey = useRef(null);
  useEffect(() => {
    if (setKey === null) return;
    if (lastSetKey.current !== null && lastSetKey.current !== setKey) { loadTrades(); loadAnalytics(); }
    lastSetKey.current = setKey;
  }, [setKey, loadTrades, loadAnalytics]);
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => { if (document.visibilityState === 'visible') setNowMs(Date.now()); }, 1000);
    return () => clearInterval(t);
  }, []);

  async function sync() {
    setSyncing(true); setSyncMsg('');
    try {
      const r = await syncPersonal(backendFetch);
      setSyncMsg(`Sync ${r?.status || 'requested'}`);
      await Promise.all([loadPositions(), loadTrades(), loadAnalytics()]);
    } catch (e) { setSyncMsg(''); setPosError(message(e, 'Sync failed')); }
    finally { setSyncing(false); }
  }

  const items = positions?.items || [];
  const todayKey = new Date(Date.now() + 330 * 60_000).toISOString().slice(0, 10);
  const todayClosed = (trades?.items || []).filter(t => t?.status === 'CLOSED' && String(t.exit_at || t.closed_at || '').slice(0, 10) === todayKey);
  const todayNet = aggregatePnlContract(todayClosed, 'net_today');
  useEffect(() => {
    setClosedOpen(defaultClosedOpen(readClosedOpen(), items.length > 0, Boolean(positions)));
  }, [items.length, positions]);
  const onClosedToggle = event => {
    const next = event.currentTarget.open;
    setClosedOpen(next);
    writeClosedOpen(next);
  };
  const age = kiteReadAge(positions?.sync, nowMs);
  const meta = positions
    ? `${items.length} open · Kite positions via Trade Tracker · ${age ? `Kite read ${fmtTime(age.at)} IST (${age.seconds} s ago)${age.degraded ? ' · last read failed' : ''}` : 'Kite not read yet'}`
    : 'Loading…';
  const setDate = key => event => setRange(r => ({ ...r, [key]: event.target.value }));

  return <main className={styles.page}>
    <PageHeader title="Personal trades" meta={<span title={age?.title}>{meta}</span>} purpose="Your own Kite trades, read-only. Open positions come first, closed trades follow; nothing here places an order." />

    <div className={styles.strip}>
      <div data-testid="day-summary"
        title="Today's figures from the Trade Tracker (fills basis, FIFO; charges per executed order from costs.yaml). A trade is a completed leg; entries vs the limit is information only.">
        <KpiStrip day={positions?.day} positions={positions?.items} trades={trades?.items} now={nowMs} analytics={analytics}
          periodLabel={(PERIODS.find(([k]) => k === period) || [])[1]?.toLowerCase() || period} />
      </div>
      <DayBudget day={positions?.day} />
      <p className={styles.notice}>
        Your own positions, marked “{PERSONAL_LABEL}”: rule levels are decision support, not advice; MIA never places, modifies or cancels orders.
      </p>
      {syncMsg ? <p className={styles.message} role="status">{syncMsg}</p> : null}
    </div>

    <section className={styles.panel} aria-labelledby="pt-open">
      <div className={styles.panelHead}>
        <h2 id="pt-open" className={styles.panelTitle}>Open positions</h2>
        <span className={styles.badge}>{PERSONAL_LABEL}</span>
        <span className={styles.spacer} />
        <button type="button" className={styles.button} onClick={sync} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync now'}</button>
      </div>
      {posError ? <p className={styles.error} role="alert">{posError}</p> : null}
      {positions && !items.length && !posError ? <EmptyState kind="nodata" title="No open positions in the Kite account">
        Either nothing is open right now, or Kite is not logged in on this machine (<Link href="/settings">Settings</Link>). Closed trades are listed below.
      </EmptyState> : null}
      <OpenPositionsTable items={items} onSync={sync} syncing={syncing} />
    </section>

    <details className={styles.closedPanel} open={closedOpen} onToggle={onClosedToggle}>
      <summary className={styles.closedSummary}>
        <span className={styles.closedSummaryLine}>
          <span className={styles.panelTitle}>Closed today ({positions?.day ? fmtInt(positions.day.trades) : DASH})</span>
          <span className={styles.closedNet} data-tone={todayNet.value > 0 ? 'up' : todayNet.value < 0 ? 'down' : undefined} title={todayNet.value == null ? todayNet.reason : todayNet.basis}>net {todayNet.value == null ? `UNAVAILABLE · ${todayNet.reason}` : fmtRupees(todayNet.value)}</span>
        </span>
        <span className={styles.source}>per-leg P&amp;L · closed table shows the selected range</span>
      </summary>
      <div className={styles.panelHead}>
        <span className={styles.spacer} />
        <label className={styles.field}>From<input type="date" value={range.from} max={range.to || undefined} onChange={setDate('from')} /></label>
        <label className={styles.field}>To<input type="date" value={range.to} min={range.from || undefined} onChange={setDate('to')} /></label>
      </div>
      <span className={styles.source}>Source: Trade Tracker personal ledger (Kite fills and Console tradebook import). Totals are computed from the rows shown.</span>
      {tradeError ? <p className={styles.error} role="alert">{tradeError}</p> : null}
      {trades ? <ClosedTradesTable items={trades.items} /> : (!tradeError ? <p className={styles.empty}>Loading…</p> : null)}
      <TradebookImport fetcher={backendFetch} onImported={loadTrades} />
      <p className={styles.notice}>Kite&apos;s API gives only today&apos;s orders and fills; older history comes from the Console tradebook import.</p>
    </details>

    {/* T-385 (user 7 Oct): the manual trade journal (T-166) gets its page here. Kite rows are not repeated (kite={false});
        records are labelled MANUAL, evidence only, and never feed risk limits or approvals. */}
    <ManualTradeJournal kite={false} title="Manual trade journal" />

    <Performance data={analytics} error={anaError} period={period} onPeriod={setPeriod} />
  </main>;
}
