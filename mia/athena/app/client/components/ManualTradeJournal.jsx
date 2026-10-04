'use client';

import { Fragment, cloneElement, useCallback, useEffect, useId, useMemo, useState } from 'react';
import { backendFetch } from '@/lib/api-client';
import { trackerBaseUrl } from '@/lib/backend-transport';
import { useOrchestratorIdeas } from './dashboard/useDashboardData';
import styles from './ManualTradeJournal.module.css';

// T-166 manual trade journal. Records what the user traded by hand, as evidence for the post-market review.
// It never places, sizes, approves or rejects anything; MIA stays in SHADOW. Records carry source "MANUAL".
// The Trade Tracker owns the data (SQLite, /api/tracker/manual-trades), reached through the T-129 same-origin proxy.
const TRACKER_URL = trackerBaseUrl();

const IST_TIME = { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false };
const istTime = value => (value ? new Date(value).toLocaleTimeString('en-IN', IST_TIME) : '');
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

function Warned({ warning, children }) {
  const id = useId();
  return <span className={styles.warned}>
    {cloneElement(children, { 'aria-describedby': id })}
    <span id={id} role="tooltip" className={styles.tooltip}>{warning}</span>
  </span>;
}

const EMPTY = { ideaId: '', contract: '', lots: '1', lotSize: '', entryTime: '', entryPrice: '', exitTime: '', exitPrice: '', reason: '', note: '' };

function validTime(hhmm) {
  return /^\d{2}:\d{2}$/.test(hhmm) && hhmm >= '09:15' && hhmm <= '15:30';
}

export default function ManualTradeJournal({ session: sessionProp }) {
  const session = sessionProp || todayIst();
  const ideas = useOrchestratorIdeas();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [form, setForm] = useState(EMPTY);
  const [saving, setSaving] = useState(false);
  const [exitFor, setExitFor] = useState(null);
  const [exitForm, setExitForm] = useState({ time: '', price: '' });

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
    if (!validTime(form.entryTime)) return 'Entry time must be within 09:15-15:30 IST';
    if (!(Number(form.entryPrice) > 0)) return 'Entry price must be above 0';
    if (!(Number(form.lotSize) > 0)) return 'Lot size is needed for rupee P&L (from the contract)';
    if (Boolean(form.exitTime) !== Boolean(form.exitPrice)) return 'Exit needs both time and price (or leave both empty)';
    if (form.exitTime && !validTime(form.exitTime)) return 'Exit time must be within 09:15-15:30 IST';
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
    if (!validTime(exitForm.time)) { setMessage('Exit time must be within 09:15-15:30 IST'); return; }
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

  return <section aria-labelledby="manual-journal-title" className={styles.panel}>
    <header className={styles.head}>
      <h2 id="manual-journal-title" className={styles.title}>Manual trades <span className={styles.session}>{session}</span></h2>
      <span className={styles.badge} title="Records what you traded yourself. MIA stays in SHADOW; nothing is placed, sized or approved.">MANUAL · evidence only</span>
      {summary && <span className={styles.total} title={summary.pnl_basis}>
        {summary.count} trade{summary.count === 1 ? '' : 's'}{summary.open ? ` · ${summary.open} open` : ''} · <b data-tone={tone(summary.gross_pnl_rupees)}>{rupees(summary.gross_pnl_rupees)}</b> gross
      </span>}
    </header>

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
      <label>Entry IST<input type="time" min="09:15" max="15:30" required value={form.entryTime} onChange={set('entryTime')} /></label>
      <label>Entry ₹<input type="number" min={0.05} step={0.05} required value={form.entryPrice} onChange={set('entryPrice')} /></label>
      <label title="Leave exit empty if still open; add it later from the list">Exit IST<input type="time" min="09:15" max="15:30" value={form.exitTime} onChange={set('exitTime')} /></label>
      <label>Exit ₹<input type="number" min={0.05} step={0.05} value={form.exitPrice} onChange={set('exitPrice')} /></label>
      <label className={styles.span2}>Reason<input required maxLength={500} value={form.reason} onChange={set('reason')} placeholder="Why you took it" /></label>
      <label className={styles.span2}>Note<input maxLength={1000} placeholder="optional" value={form.note} onChange={set('note')} /></label>
      <div className={styles.submit}>
        <Warned warning="Saves a record of a trade you already placed yourself, in the Trade Tracker, as evidence for the after-market review. It places nothing, and MIA stays in SHADOW. Do not enter account numbers or passwords.">
          <button type="submit" className={styles.primary} disabled={saving}>{saving ? 'Saving…' : 'Record trade'}</button>
        </Warned>
      </div>
    </form>

    {error && <p role="alert" className={styles.error}>{error}</p>}
    {message && <p role="status" className={styles.message}>{message}</p>}

    {items.length === 0
      ? <p className={styles.empty}>{data ? 'No manual trades recorded for this session.' : (error ? '' : 'Loading…')}</p>
      : <div className={styles.tableWrap}>
        <table className={styles.table}>
          <thead><tr><th scope="col">In → out</th><th scope="col">Contract</th><th scope="col" className={styles.num}>Qty</th>
            <th scope="col" className={styles.num}>Entry</th><th scope="col" className={styles.num}>Exit</th><th scope="col" className={styles.num}>P&amp;L</th><th scope="col"><span className={styles.srOnly}>Actions</span></th></tr></thead>
          <tbody>
            {items.map(t => <Fragment key={t.id}>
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
                    <input type="time" min="09:15" max="15:30" required value={exitForm.time} aria-label="Exit time IST" onChange={e => setExitForm(v => ({ ...v, time: e.target.value }))} autoFocus />
                    <input type="number" min={0.05} step={0.05} required value={exitForm.price} aria-label="Exit price in rupees" placeholder="₹ price" onChange={e => setExitForm(v => ({ ...v, price: e.target.value }))} />
                    <button type="submit" className={styles.small}>Save exit</button>
                    <button type="button" className={styles.ghost} onClick={() => setExitFor(null)}>Cancel</button>
                  </form>
                </td>
              </tr>}
            </Fragment>)}
          </tbody>
        </table>
      </div>}
    <p className={styles.foot}>P&amp;L is gross (exit − entry) × lots × lot size, before brokerage, taxes and slippage. These records never feed MIA's risk limits or approvals.</p>
  </section>;
}
