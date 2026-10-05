'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { backendFetch } from '@/lib/api-client';
import {
  DASH, PERSONAL_LABEL, defaultRange, fmtTime, getPersonalPositions, getPersonalTrades, syncPersonal,
} from '@/lib/personal-trades';
import PageHeader, {EmptyState} from '../ui/PageHeader';
import IconButton from '../ui/IconButton';
import DaySummary from '../DaySummary';
import OpenPositionsTable from './OpenPositionsTable';
import ClosedTradesTable from './ClosedTradesTable';
import TradebookImport from './TradebookImport';
import styles from './PersonalTrades.module.css';

const REFRESH_MS = 15000;
const message = (e, fallback) => (e instanceof Error && e.message ? e.message : fallback);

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

  const loadPositions = useCallback(async () => {
    try { setPositions(await getPersonalPositions(backendFetch)); setPosError(''); }
    catch (e) { setPosError(message(e, 'Open positions unavailable')); }
  }, []);

  const loadTrades = useCallback(async () => {
    if (range.from && range.to && range.from > range.to) { setTradeError('“From” must be on or before “To”.'); return; }
    try { setTrades(await getPersonalTrades(range, backendFetch)); setTradeError(''); }
    catch (e) { setTradeError(message(e, 'Closed trades unavailable')); }
  }, [range]);

  // Auto-refresh open positions every 15 s while the page is visible; refresh at once when it becomes visible.
  useEffect(() => {
    loadPositions();
    const tick = () => { if (document.visibilityState === 'visible') loadPositions(); };
    const timer = setInterval(tick, REFRESH_MS);
    document.addEventListener('visibilitychange', tick);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', tick); };
  }, [loadPositions]);
  useEffect(() => { loadTrades(); }, [loadTrades]);

  async function sync() {
    setSyncing(true); setSyncMsg('');
    try {
      const r = await syncPersonal(backendFetch);
      setSyncMsg(`Sync ${r?.status || 'requested'}`);
      await Promise.all([loadPositions(), loadTrades()]);
    } catch (e) { setSyncMsg(''); setPosError(message(e, 'Sync failed')); }
    finally { setSyncing(false); }
  }

  const items = positions?.items || [];
  const meta = positions
    ? `${items.length} open · Kite positions via Trade Tracker${positions.as_of ? ` · as of ${fmtTime(positions.as_of)} IST` : ''} · refreshes every 15 s`
    : 'Loading…';
  const setDate = key => event => setRange(r => ({ ...r, [key]: event.target.value }));

  return <main className={styles.page}>
    <PageHeader title="Personal trades" meta={meta} purpose="Your own Kite trades, read-only. Open positions come first, closed trades follow; nothing here places an order."
      actions={<IconButton icon="refresh" label="Refresh (read-only)" onClick={() => { loadPositions(); loadTrades(); }} />} />

    <div className={styles.strip}>
      {positions?.day ? <div data-testid="day-summary"
        title="One day summary from the Trade Tracker (fills basis, FIFO). A trade is a completed leg; entries vs the limit is information only.">
        <DaySummary day={positions.day} title="Today" compact />
      </div> : null}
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

    <details className={styles.closedPanel}>
      <summary className={styles.closedSummary}>
        <h2 id="pt-closed" className={styles.panelTitle}>Closed personal trades ({trades ? trades.items.length : DASH})</h2>
        <span className={styles.source}>per-leg P&amp;L, collapsed by default · last 30 days unless you change the range</span>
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
  </main>;
}
