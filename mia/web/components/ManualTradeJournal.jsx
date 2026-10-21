'use client';

import { Fragment, useCallback, useEffect, useMemo, useState } from 'react';
import { backendFetch } from '@/lib/api-client';
import { trackerBaseUrl } from '@/lib/backend-transport';
import { LEVELS_LABEL, PERSONAL_LABEL, fmtInt, fmtPrice, fmtRupees, fmtTime, syncPersonal, toneOf } from '@/lib/personal-trades';
import { KITE_EMPTY, REFRESH_MS, headerCounts, kiteProblem, loadKiteToday, syncResult } from '@/lib/journal-view';
import { useOrchestratorIdeas } from './dashboard/useDashboardData';
import CopyKiteSymbol from './personal/CopyKiteSymbol';
import DaySummary from './DaySummary';
import styles from './ManualTradeJournal.module.css';
import WarningTooltip from './ui/WarningTooltip';
import {istClock} from '@/lib/ist-format';
import {inTradingWindow, tradingWindow} from '@/lib/trading-window';

// T-166 manual trade journal. Records what the user traded by hand, as evidence for the post-market review.
// It never places, sizes, approves or rejects anything; MIA stays in SHADOW. Records carry source "MANUAL".
// The Trade Tracker owns the data (SQLite, /api/tracker/manual-trades), reached through the T-129 same-origin proxy.
// User 5 Oct 2026: trades already in the Kite account fill the top section automatically (Tracker personal endpoints,
// read-only); the manual form is only for trades outside this Kite account and stays collapsed by default.
const TRACKER_URL = trackerBaseUrl();

const istTime = value => istClock(value);
const rupees = value => (value == null ? '–' : `${value > 0 ? '+' : value < 0 ? '−' : ''}₹${Math.abs(value).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
const price = value => (value == null ? '–' : Number(value).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

function todayIst() {
  return new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(0, 10);
}
function nowHHMM() {
  return new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(11, 16);
}
const at = (session, hhmm) => `${session}T${hhmm}:00+05:30`;

function problem(data, status) {
  const detail = data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map(d => `${(d.loc || []).slice(1).join('.') || 'input'}: ${String(d.msg || '').replace(/^Value error, /, '')}`).join('; ');
  return `Trade Tracker request failed (${status || 'unreachable'})`;
}

async function tracker(path, init) {
  let response;
  try {
    response = await backendFetch(`${TRACKER_URL}${path}`, { cache: 'no-store', ...init,
      headers: init?.body ? { 'Content-Type': 'application/json' } : undefined });
  } catch { throw new Error('Trade Tracker unreachable'); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(problem(data, response.status));
  return data;
}

// Open positions first; closed legs of the day sit in a collapsed "Closed today" fold with their own P&L (T-256, FT-03).
export function KiteTodayBody({ view }) {
  const openRows = view?.open || [];
  const closedRows = view?.closed || [];
  const tableFor = (list, caption) => <div className={styles.tableWrap}>
    <table className={styles.table}>
      <caption className={styles.srOnly}>{caption} {LEVELS_LABEL}.</caption>
      <thead><tr><th scope="col">Contract</th><th scope="col" className={styles.num}>Qty</th><th scope="col" className={styles.num}>Avg</th>
        <th scope="col" className={styles.num}>LTP / exit</th><th scope="col" className={styles.num}>P&amp;L</th></tr></thead>
      <tbody>
        {list.map(r => <tr key={r.key}>
          <td className={styles.contract}>
            <span className={styles.name}>{r.name}</span>
            <span className={r.state === 'OPEN' ? styles.stateOpen : styles.stateClosed}>{r.state === 'OPEN' ? 'open' : `closed ${fmtTime(r.at)}`}</span>
            <CopyKiteSymbol symbol={r.symbol} exchange={r.exchange} />
            {r.levels && <small title={`${r.levels} · ${r.levelsLabel}`}>{r.levels}</small>}
          </td>
          <td className={styles.num}>{fmtInt(r.quantity)}</td>
          <td className={styles.num}>{fmtPrice(r.entry)}</td>
          <td className={styles.num} title={r.markLabel}>{fmtPrice(r.mark)}<small className={styles.markLabel}>{r.markLabel}</small></td>
          <td className={styles.num} data-tone={toneOf(r.pnl)} title={r.pnlBasis}>{fmtRupees(r.pnl)}</td>
        </tr>)}
      </tbody>
    </table>
  </div>;
  return <>
    <DaySummary day={view.day} title="Kite day summary" />
    {openRows.length === 0
      ? <p className={styles.empty}>{closedRows.length === 0 ? KITE_EMPTY : 'No open positions in the Kite account'}</p>
      : tableFor(openRows, `Open ${PERSONAL_LABEL.toLowerCase()}s from the Kite account, via the Trade Tracker.`)}
    {closedRows.length > 0 && <details className={styles.closedFold}>
      <summary className={styles.closedSummary}>Closed today ({fmtInt(view.totals.closed)})</summary>
      {tableFor(closedRows, 'Closed legs today from the Kite account. P&L per completed leg, gross.')}
    </details>}
  </>;
}

// Today's personal positions and closed trades from the Kite account (Trade Tracker personal ledger). Read-only.
function KiteToday({ onView }) {
  const [view, setView] = useState(null);
  const [error, setError] = useState('');
  const [syncing, setSyncing] = useState(false);
  const [syncMsg, setSyncMsg] = useState('');

  const load = useCallback(async () => {
    try { const v = await loadKiteToday(backendFetch); setView(v); setError(v.error); onView(v); }
    catch (e) { setError(kiteProblem(e)); }
  }, [onView]);

  // Refresh every 30 s while the page is visible, and at once when it becomes visible again.
  useEffect(() => {
    load();
    const tick = () => { if (document.visibilityState === 'visible') load(); };
    const timer = setInterval(tick, REFRESH_MS);
    document.addEventListener('visibilitychange', tick);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', tick); };
  }, [load]);

  async function sync() {
    setSyncing(true); setSyncMsg('');
    try { setSyncMsg(syncResult(await syncPersonal(backendFetch))); await load(); }
    catch (e) { setSyncMsg(kiteProblem(e)); }
    finally { setSyncing(false); }
  }

  return <section aria-labelledby="kite-today-title" className={styles.kite}>
    <div className={styles.subhead}>
      <h3 id="kite-today-title" className={styles.subtitle}>From your Kite account (automatic)</h3>
      <span className={styles.meta}>{view?.asOf ? `as of ${fmtTime(view.asOf)} IST · ` : ''}refreshes every 30 s</span>
      <button type="button" className={styles.small} onClick={sync} disabled={syncing}
        title="Ask the Trade Tracker to read Kite positions now (read-only; places nothing)">{syncing ? 'Syncing…' : 'Sync from Kite'}</button>
    </div>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {view?.syncNote && !error && <p role="alert" className={styles.error}>{view.syncNote}</p>}
    {syncMsg && <p role="status" className={styles.message}>{syncMsg}</p>}
    {!view ? (!error && <p className={styles.empty}>Loading…</p>) : <KiteTodayBody view={view} />}
  </section>;
}

const EMPTY = { ideaId: '', contract: '', lots: '1', lotSize: '', entryTime: '', entryPrice: '', exitTime: '', exitPrice: '', reason: '', note: '' };

// T-906 (SSOT-06): the valid fill window is the session schedule's (the span the Trade Tracker checks with
// market_schedule.trading_window: F&O trades to its own close after the closing auction), never a 15:30 literal. Without
// the schedule only the format is checked here and the Trade Tracker, which reads the same schedule, decides.
function validTime(hhmm, window) {
  if (!/^\d{2}:\d{2}$/.test(hhmm)) return false;
  return window ? inTradingWindow(hhmm, window) : true;
}

export function timeProblem(label, window) {
  return window ? `${label} time must be within ${window.openText}-${window.closeText} IST`
    : `${label} time must be HH:MM IST (market hours UNAVAILABLE here: the session schedule did not load; the Trade Tracker checks them)`;
}

// T-385: `kite={false}` when mounted on Personal trades, which already lists the Kite positions and closed trades: the
// journal then shows only the hand-recorded trades (no second copy of the Kite rows). `title` names the panel.
// `schedule` (T-906): the parsed config/session_schedule.yaml from the page's server config, for the fill window.
export default function ManualTradeJournal({ session: sessionProp, kite: showKite = true, title, schedule = null }) {
  const session = sessionProp || todayIst();
  const fill = tradingWindow(schedule, session);
  const ideas = useOrchestratorIdeas();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [form, setForm] = useState(EMPTY);
  const [saving, setSaving] = useState(false);
  const [exitFor, setExitFor] = useState(null);
  const [exitForm, setExitForm] = useState({ time: '', price: '' });
  const [kite, setKite] = useState(null);

  const load = useCallback(async () => {
    try { setData(await tracker(`/api/tracker/manual-trades?session=${encodeURIComponent(session)}`)); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'Manual trades unavailable'); }
  }, [session]);
  useEffect(() => { load(); }, [load]);

  // Today's MIA F&O ideas (long CE/PE) with their contract facts, if the Orchestrator has any.
  const ideaOptions = useMemo(() => {
    const fno = ideas.data?.fno || {};
    return [...(fno.calls || []), ...(fno.puts || [])]
      .filter(i => i.idea_id && i.contract_to_watch)
      .map(i => ({ id: i.idea_id, contract: i.contract_to_watch.tradingsymbol || i.contract_to_watch.label || i.symbol,
        label: `${i.contract_to_watch.label || i.contract_to_watch.tradingsymbol || i.symbol} · ${i.status || 'idea'}${i.entry_at ? ` ${istTime(i.entry_at)}` : ''}`,
        lotSize: i.contract_to_watch.lot_size }));
  }, [ideas.data]);

  const set = key => event => setForm(v => ({ ...v, [key]: event.target.value }));
  function pickIdea(event) {
    const pick = ideaOptions.find(o => o.id === event.target.value);
    setForm(v => ({ ...v, ideaId: event.target.value,
      ...(pick ? { contract: pick.contract, lotSize: pick.lotSize ? String(pick.lotSize) : v.lotSize } : {}) }));
  }

  function clientProblem() {
    if (!validTime(form.entryTime, fill)) return timeProblem('Entry', fill);
    if (!(Number(form.entryPrice) > 0)) return 'Entry price must be above 0';
    if (!(Number(form.lotSize) > 0)) return 'Lot size is needed for rupee P&L (from the contract)';
    if (Boolean(form.exitTime) !== Boolean(form.exitPrice)) return 'Exit needs both time and price (or leave both empty)';
    if (form.exitTime && !validTime(form.exitTime, fill)) return timeProblem('Exit', fill);
    if (form.exitTime && form.exitTime <= form.entryTime) return 'Exit must be after entry';
    if (form.exitPrice && !(Number(form.exitPrice) > 0)) return 'Exit price must be above 0';
    return '';
  }

  async function record(event) {
    event.preventDefault();
    const bad = clientProblem();
    if (bad) { setMessage(bad); return; }
    setSaving(true);
    try {
      const body = { session, contract: form.contract.trim(), idea_id: form.ideaId || null, side: 'BUY',
        lots: Number(form.lots), lot_size: Number(form.lotSize), entry_at: at(session, form.entryTime), entry_price: Number(form.entryPrice),
        reason: form.reason.trim(), note: form.note.trim() };
      if (form.exitTime) Object.assign(body, { exit_at: at(session, form.exitTime), exit_price: Number(form.exitPrice) });
      const saved = await tracker('/api/tracker/manual-trades', { method: 'POST', body: JSON.stringify(body) });
      setMessage(`Recorded ${saved.trade.contract} at ${istTime(saved.trade.entry_at)} IST`);
      setForm(v => ({ ...EMPTY, lots: v.lots, lotSize: v.lotSize }));
      await load();
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Not recorded'); }
    finally { setSaving(false); }
  }

  function openExit(trade) {
    setExitFor(trade.id);
    setExitForm({ time: trade.exit_at ? istTime(trade.exit_at) : nowHHMM(), price: trade.exit_price != null ? String(trade.exit_price) : '' });
  }

  async function saveExit(event, trade) {
    event.preventDefault();
    const exitWindow = tradingWindow(schedule, trade.session);
    if (!validTime(exitForm.time, exitWindow)) { setMessage(timeProblem('Exit', exitWindow)); return; }
    if (!(Number(exitForm.price) > 0)) { setMessage('Exit price must be above 0'); return; }
    try {
      await tracker(`/api/tracker/manual-trades/${encodeURIComponent(trade.id)}`, { method: 'PATCH',
        body: JSON.stringify({ exit_at: at(trade.session, exitForm.time), exit_price: Number(exitForm.price) }) });
      setMessage(`Exit recorded for ${trade.contract}`); setExitFor(null); await load();
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Exit not recorded'); }
  }

  const items = data?.items || [];
  const summary = data?.summary;
  const tone = v => (v > 0 ? 'up' : v < 0 ? 'down' : undefined);
  const counts = headerCounts(kite, summary);
  const openManual = items.filter(t => t.exit_price == null);
  const closedManual = items.filter(t => t.exit_price != null);
  const manualTable = list => <div className={styles.tableWrap}>
        <table className={styles.table}>
          <thead><tr><th scope="col">In → out</th><th scope="col">Contract</th><th scope="col" className={styles.num}>Qty</th>
            <th scope="col" className={styles.num}>Entry</th><th scope="col" className={styles.num}>Exit</th><th scope="col" className={styles.num}>P&amp;L</th><th scope="col"><span className={styles.srOnly}>Actions</span></th></tr></thead>
          <tbody>
            {list.map(t => <Fragment key={t.id}>
              <tr>
                <td className={styles.time}>{istTime(t.entry_at)} → {t.exit_at ? istTime(t.exit_at) : <span className={styles.open}>open</span>}</td>
                <td className={styles.contract} title={[t.reason, t.note, t.idea_id ? `MIA idea ${t.idea_id}` : ''].filter(Boolean).join(' · ')}>
                  {t.contract}{t.idea_id && <span className={styles.link}>MIA</span>}<small>{t.reason}</small>
                </td>
                <td className={styles.num}>{t.lots}×{t.lot_size}</td>
                <td className={styles.num}>{price(t.entry_price)}</td>
                <td className={styles.num}>{price(t.exit_price)}</td>
                <td className={styles.num} data-tone={tone(t.pnl_rupees)}>{rupees(t.pnl_rupees)}</td>
                <td className={styles.actions}>
                  <button type="button" className={styles.small} onClick={() => (exitFor === t.id ? setExitFor(null) : openExit(t))}
                    aria-expanded={exitFor === t.id} aria-controls={`exit-${t.id}`}>
                    {t.exit_price != null ? 'Fix exit' : 'Add exit'}
                  </button>
                </td>
              </tr>
              {exitFor === t.id && <tr className={styles.exitRow} id={`exit-${t.id}`}>
                <td colSpan={7}>
                  <form className={styles.exitForm} onSubmit={e => saveExit(e, t)} aria-label={`Exit for ${t.contract}`}>
                    <span>{t.exit_price != null ? 'Correct exit (the earlier value is kept)' : `Exit for ${t.contract}`}</span>
                    <input type="time" min={tradingWindow(schedule, t.session)?.openText} max={tradingWindow(schedule, t.session)?.closeText} required value={exitForm.time} aria-label="Exit time IST" onChange={e => setExitForm(v => ({ ...v, time: e.target.value }))} autoFocus />
                    <input type="number" min={0.05} step={0.05} required value={exitForm.price} aria-label="Exit price in rupees" placeholder="₹ price" onChange={e => setExitForm(v => ({ ...v, price: e.target.value }))} />
                    <button type="submit" className={styles.small}>Save exit</button>
                    <button type="button" className={styles.ghost} onClick={() => setExitFor(null)}>Cancel</button>
                  </form>
                </td>
              </tr>}
            </Fragment>)}
          </tbody>
        </table>
      </div>;

  return <section aria-labelledby="manual-journal-title" className={styles.panel}>
    <header className={styles.head}>
      <h2 id="manual-journal-title" className={styles.title}>{title || 'Today’s trades'} <span className={styles.session}>{session}</span></h2>
      <span className={styles.totals}>
        {counts.manual && <span className={styles.total} title={`Recorded by hand, separate from the Kite figures${showKite ? ' above' : ''}. ${summary.pnl_basis || ''}`}>
          {counts.manual} · <b data-tone={tone(counts.manualPnl)}>{rupees(counts.manualPnl)}</b> gross</span>}
      </span>
    </header>

    {showKite ? <KiteToday onView={setKite} /> : null}

    <details className={styles.manual}>
      <summary className={styles.manualSummary}>
        <span>Add a trade not in this Kite account</span>
        <span className={styles.badge} title="Records what you traded yourself elsewhere. MIA stays in SHADOW; nothing is placed, sized or approved.">MANUAL · evidence only</span>
      </summary>
    <form onSubmit={record} className={styles.form} aria-label="Record a manual trade">
      <label className={styles.span3}>Contract
        <input required maxLength={80} value={form.contract} onChange={set('contract')} placeholder="e.g. NIFTY 25000 CE 7 Oct" />
      </label>
      <label className={styles.span3}>From MIA idea
        <select value={form.ideaId} onChange={pickIdea} disabled={!ideaOptions.length}>
          <option value="">{ideaOptions.length ? 'None (my own trade)' : (ideas.error ? 'Ideas unavailable' : 'No MIA F&O ideas today')}</option>
          {ideaOptions.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
        </select>
      </label>
      <label>Side<input value="BUY" readOnly aria-readonly="true" className={styles.fixed} title="Long positions only (buy CE / buy PE)" /></label>
      <label>Lots<input type="number" min={1} max={50} step={1} required value={form.lots} onChange={set('lots')} /></label>
      <label>Lot size<input type="number" min={1} step={1} required value={form.lotSize} onChange={set('lotSize')} placeholder="qty/lot" /></label>
      <label>Entry IST<input type="time" min={fill?.openText} max={fill?.closeText} required value={form.entryTime} onChange={set('entryTime')} /></label>
      <label>Entry ₹<input type="number" min={0.05} step={0.05} required value={form.entryPrice} onChange={set('entryPrice')} /></label>
      <label title="Leave exit empty if still open; add it later from the list">Exit IST<input type="time" min={fill?.openText} max={fill?.closeText} value={form.exitTime} onChange={set('exitTime')} /></label>
      <label>Exit ₹<input type="number" min={0.05} step={0.05} value={form.exitPrice} onChange={set('exitPrice')} /></label>
      <label className={styles.span2}>Reason<input required maxLength={500} value={form.reason} onChange={set('reason')} placeholder="Why you took it" /></label>
      <label className={styles.span2}>Note<input maxLength={1000} placeholder="optional" value={form.note} onChange={set('note')} /></label>
      <div className={styles.submit}>
        <WarningTooltip className={styles.warned} tooltipClassName={styles.tooltip} warning="Saves a record of a trade you already placed yourself, in the Trade Tracker, as evidence for the after-market review. It places nothing, and MIA stays in SHADOW. Do not enter account numbers or passwords.">
          <button type="submit" className={styles.primary} disabled={saving}>{saving ? 'Saving…' : 'Record trade'}</button>
        </WarningTooltip>
      </div>
    </form>
    {items.length === 0 && <p className={styles.empty}>{data ? 'No manual trades recorded for this session.' : (error ? '' : 'Loading…')}</p>}
    </details>

    {error && <p role="alert" className={styles.error}>{error}</p>}
    {message && <p role="status" className={styles.message}>{message}</p>}

    {items.length > 0 && <section aria-labelledby="manual-trades-title" className={styles.kite}>
      <h3 id="manual-trades-title" className={styles.subtitle}>Manual trades (recorded by hand, not read from Kite)</h3>
      {openManual.length === 0 ? <p className={styles.empty}>No open manual trades</p> : manualTable(openManual)}
      {closedManual.length > 0 && <details className={styles.closedFold}>
        <summary className={styles.closedSummary}>Closed manual trades ({closedManual.length})</summary>
        {manualTable(closedManual)}
      </details>}
    </section>}
    <p className={styles.foot}>{showKite ? 'Kite rows are read-only from your account. ' : 'Kite positions and closed trades are listed above, read-only from your account. '}Manual P&amp;L is gross (exit − entry) × lots × lot size, before brokerage, taxes and slippage. These records never feed MIA's risk limits or approvals.</p>
  </section>;
}
