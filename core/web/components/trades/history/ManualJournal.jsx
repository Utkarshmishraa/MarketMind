'use client';
// T-166 / T-385, restored 9 Nov 2026 (owner: "refactor, not change"): the manual trade journal, moved back from
// components/ManualTradeJournal.jsx (deleted in the 9 Nov Trades rebuild) without its Kite part (Trades lists your Kite
// trades already). It records a trade you placed yourself OUTSIDE this Kite account, as evidence for the review
// (GET / POST / PATCH /api/trades/manual-trades; source MANUAL). It never places, sizes, approves or rejects anything,
// and these records never feed a risk limit or an approval. Fill times are checked against the served session schedule.
import {useCallback, useEffect, useMemo, useState} from 'react';
import {backendFetch} from '@/lib/api-client';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {dayWords, istClock} from '@/lib/ist-format';
import {exactMoney} from '@/lib/ui-core/money.js';
import {inTradingWindow, tradingWindow} from '@/lib/trading-window';
import {F} from '@/lib/desk-shared';
import {useIdeaList} from '@/components/dashboard/useDashboardData';
import WarningTooltip from '@/components/ui/WarningTooltip';
import ManualTable from './ManualTable';
import {shortContract} from '../trades-words';
import styles from './Journal.module.css';
import {Chip} from '@/components/ui';

export const EMPTY = {ideaId: '', contract: '', lots: '1', lotSize: '', entryTime: '', entryPrice: '', exitTime: '', exitPrice: '', reason: '', note: ''};
const at = (session, hhmm) => `${session}T${hhmm}:00+05:30`;
const nowHHMM = () => new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(11, 16);

function problem(data, status) {
  const detail = data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map(d => `${(d.loc || []).slice(1).join('.') || 'input'}: ${String(d.msg || '').replace(/^Value error, /, '')}`).join('; ');
  return `Trade record request failed (${status || 'unreachable'})`;
}
async function tracker(path, init) {
  let response;
  try {
    response = await backendFetch(`${trackerBaseUrl()}${path}`, {cache: 'no-store', ...init,
      headers: init?.body ? {'Content-Type': 'application/json'} : undefined});
  } catch { throw new Error('Trade record unavailable'); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(problem(data, response.status));
  return data;
}

// T-906: the valid fill window is the session schedule's, never a 15:30 literal; without the schedule only the format
// is checked here and the trade record, which reads the same schedule, decides.
export function validTime(hhmm, window) {
  if (!/^\d{2}:\d{2}$/.test(hhmm)) return false;
  return window ? inTradingWindow(hhmm, window) : true;
}
export const timeProblem = (label, window) => (window ? `${label} time must be within ${window.openText}-${window.closeText} IST`
  : `${label} time must be HH:MM IST (session schedule is unavailable; the trade record checks market hours)`);

/** The form's own check before it asks the trade record (old ManualTradeJournal clientProblem). */
export function formProblem(form, fill) {
  if (!validTime(form.entryTime, fill)) return timeProblem('Entry', fill);
  if (!(Number(form.entryPrice) > 0)) return 'Entry price must be above 0';
  if (!(Number(form.lotSize) > 0)) return 'Lot size is needed for rupee P&L (from the contract)';
  if (Boolean(form.exitTime) !== Boolean(form.exitPrice)) return 'Exit needs both time and price (or leave both empty)';
  if (form.exitTime && !validTime(form.exitTime, fill)) return timeProblem('Exit', fill);
  if (form.exitTime && form.exitTime <= form.entryTime) return 'Exit must be after entry';
  if (form.exitPrice && !(Number(form.exitPrice) > 0)) return 'Exit price must be above 0';
  return '';
}

export default function ManualJournal({session: sessionProp, schedule = null}) {
  const session = sessionProp || F.todayIst();
  const fill = tradingWindow(schedule, session);
  const ideas = useIdeaList();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [form, setForm] = useState(EMPTY);
  const [saving, setSaving] = useState(false);
  const [exitFor, setExitFor] = useState(null);
  const [exitForm, setExitForm] = useState({time: '', price: ''});
  const load = useCallback(async () => {
    try { setData(await tracker(`/api/trades/manual-trades?session=${encodeURIComponent(session)}`)); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'Manual trades unavailable'); }
  }, [session]);
  useEffect(() => { load(); }, [load]);
  const ideaOptions = useMemo(() => {   // today's F&O ideas with their contract, if the ideas service has any
    const fno = ideas.data?.fno || {};
    return [...(fno.calls || []), ...(fno.puts || [])].filter(i => i.idea_id && i.contract_to_watch)
      .map(i => ({id: i.idea_id, contract: i.contract_to_watch.tradingsymbol || i.contract_to_watch.label || i.symbol,
        label: `${shortContract(i.contract_to_watch.label || i.contract_to_watch.tradingsymbol || i.symbol)}${i.entry_at ? ` ${istClock(i.entry_at)}` : ''}`,
        lotSize: i.contract_to_watch.lot_size}));
  }, [ideas.data]);
  const set = key => e => setForm(v => ({...v, [key]: e.target.value}));
  const pickIdea = e => { const p = ideaOptions.find(o => o.id === e.target.value);
    setForm(v => ({...v, ideaId: e.target.value, ...(p ? {contract: p.contract, lotSize: p.lotSize ? String(p.lotSize) : v.lotSize} : {})})); };
  async function record(e) {
    e.preventDefault();
    const bad = formProblem(form, fill);
    if (bad) { setMessage(bad); return; }
    setSaving(true);
    try {
      const body = {session, contract: form.contract.trim(), idea_id: form.ideaId || null, side: 'BUY', lots: Number(form.lots),
        lot_size: Number(form.lotSize), entry_at: at(session, form.entryTime), entry_price: Number(form.entryPrice),
        reason: form.reason.trim(), note: form.note.trim()};
      if (form.exitTime) Object.assign(body, {exit_at: at(session, form.exitTime), exit_price: Number(form.exitPrice)});
      const saved = await tracker('/api/trades/manual-trades', {method: 'POST', body: JSON.stringify(body)});
      setMessage(`Recorded ${saved.trade.contract} at ${istClock(saved.trade.entry_at)} IST`);
      setForm(v => ({...EMPTY, lots: v.lots, lotSize: v.lotSize}));
      await load();
    } catch (err) { setMessage(err instanceof Error ? err.message : 'Not recorded'); } finally { setSaving(false); }
  }
  const exit = {forId: exitFor, form: exitForm, setForm: setExitForm, close: () => setExitFor(null),
    open: t => { setExitFor(t.id); setExitForm({time: t.exit_at ? istClock(t.exit_at) : nowHHMM(), price: t.exit_price != null ? String(t.exit_price) : ''}); },
    save: async (e, t) => {
      e.preventDefault();
      const w = tradingWindow(schedule, t.session);
      if (!validTime(exitForm.time, w)) { setMessage(timeProblem('Exit', w)); return; }
      if (!(Number(exitForm.price) > 0)) { setMessage('Exit price must be above 0'); return; }
      try {
        await tracker(`/api/trades/manual-trades/${encodeURIComponent(t.id)}`, {method: 'PATCH',
          body: JSON.stringify({exit_at: at(t.session, exitForm.time), exit_price: Number(exitForm.price)})});
        setMessage(`Exit recorded for ${t.contract}`); setExitFor(null); await load();
      } catch (err) { setMessage(err instanceof Error ? err.message : 'Exit not recorded'); }
    }};
  const items = data?.items || [], summary = data?.summary;
  const open = items.filter(t => t.exit_price == null), closed = items.filter(t => t.exit_price != null);
  return <section className={styles.panel} data-testid="manual-journal" aria-label="Manual trade journal">
    <p className={styles.head}><span data-testid="manual-day" title={session}>{dayWords(session) || session}</span>{summary ? <span>Manual {summary.count}{summary.open ? ` (${summary.open} open)` : ''} · <b>{exactMoney(summary.gross_pnl_rupees, {sign: true})}</b> gross</span> : null}</p>
    <details className={styles.manual}>
      <summary>Add a trade outside Kite</summary>
      <p className={styles.dim}><Chip tone="info">MANUAL · evidence only</Chip> A trade you placed yourself outside this Kite account.</p>
      <form onSubmit={record} className={styles.form} aria-label="Record a manual trade">
        <label className={styles.span3}>Contract<input required maxLength={80} value={form.contract} onChange={set('contract')} placeholder="e.g. NIFTY 25000 CE 7 Oct" /></label>
        <label className={styles.span3}>From an idea<select value={form.ideaId} onChange={pickIdea} disabled={!ideaOptions.length}>
          <option value="">{ideaOptions.length ? 'None (my own trade)' : ideas.error ? 'Ideas unavailable' : 'No F&O ideas today'}</option>
          {ideaOptions.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
        <label>Side<input value="BUY" readOnly aria-readonly="true" title="Long positions only (buy CE / buy PE)" /></label>
        <label>Lots<input type="number" min={1} max={50} step={1} required value={form.lots} onChange={set('lots')} /></label>
        <label>Lot size<input type="number" min={1} step={1} required value={form.lotSize} onChange={set('lotSize')} placeholder="qty/lot" /></label>
        <label>Entry IST<input type="time" min={fill?.openText} max={fill?.closeText} required value={form.entryTime} onChange={set('entryTime')} /></label>
        <label>Entry ₹<input type="number" min={0.05} step={0.05} required value={form.entryPrice} onChange={set('entryPrice')} /></label>
        <label title="Leave exit empty if still open; add it later from the list">Exit IST<input type="time" min={fill?.openText} max={fill?.closeText} value={form.exitTime} onChange={set('exitTime')} /></label>
        <label>Exit ₹<input type="number" min={0.05} step={0.05} value={form.exitPrice} onChange={set('exitPrice')} /></label>
        <label className={styles.span2}>Reason<input required maxLength={500} value={form.reason} onChange={set('reason')} placeholder="Why you took it" /></label>
        <label className={styles.span2}>Note<input maxLength={1000} placeholder="optional" value={form.note} onChange={set('note')} /></label>
        <div className={styles.submit}><WarningTooltip className={styles.warned} tooltipClassName={styles.tooltip} warning="Saves a record of a trade you already placed yourself, as evidence for the after-market review. It places nothing. Do not enter account numbers or passwords.">
          <button type="submit" className="ui-btn" disabled={saving}>{saving ? 'Saving…' : 'Record trade'}</button></WarningTooltip></div>
      </form>
      {items.length === 0 ? <p className={styles.dim}>{data ? 'No manual trades recorded for this session.' : error ? '' : 'Loading…'}</p> : null}
    </details>
    {error ? <p role="alert" className={styles.error}>{error}</p> : null}
    {message ? <p role="status" className={styles.dim}>{message}</p> : null}
    {items.length ? <>
      {open.length ? <ManualTable list={open} exit={exit} schedule={schedule} /> : <p className={styles.dim}>No open manual trades</p>}
      {closed.length ? <details><summary>Closed manual trades ({closed.length})</summary><ManualTable list={closed} exit={exit} schedule={schedule} /></details> : null}
    </> : null}
    <p className={styles.dim}>Manual P&amp;L is gross (exit − entry) × lots × lot size, before brokerage, taxes and slippage. These records never feed the system&apos;s risk limits or approvals.</p>
  </section>;
}
