'use client';

import Link from 'next/link';
import { cloneElement, useCallback, useEffect, useId, useRef, useState } from 'react';
import { addSessionNote, addSessionScreenshot, backendFetch, confirmSessionStep, getSessionNotes, getSessionToday } from '@/lib/api-client';
import { orchestratorBaseUrl } from '@/lib/backend-transport';
import PageHeader from './ui/PageHeader';
import IconButton from './ui/IconButton';
import ManualTradeJournal from './ManualTradeJournal';
import styles from './SessionControl.module.css';
import {istClock} from '@/lib/ist-format';

// One place for everything the operator does on a market day. Each action states its warning in a
// tooltip (hover or keyboard focus, linked with aria-describedby), so nothing is clicked without knowing the effect.
const STEPS = [
  {
    step: 'zerodha_login', check: 'Zerodha session', title: 'Log in to Zerodha', when: 'before 09:15 IST',
    action: { label: 'Connect', href: '/settings' },
    warning: 'Opens Settings → Connect Zerodha. Logs in for live market data only. MIA never places, modifies or cancels orders. Never share the login link or token; the token expires every day.',
  },
  {
    step: 'health_check', check: 'Services', title: 'Health check', when: 'before 09:15 and after any restart',
    action: { label: 'Re-check', refresh: true },
    warning: 'Read-only: it only asks each service whether it is running. A FAIL here means wait or restart (wsl -u root -- marketmind restart); do not trade on stale data.',
  },
  {
    step: 'mode_check', check: ['Trading mode SHADOW', 'Telegram forwarding OFF'], title: 'SHADOW mode, forwarding OFF', when: 'before 09:15',
    action: { label: 'Orchestrator', href: '/orchestrator' },
    warning: 'This page only shows the state; it cannot change it. SHADOW means signals are recorded, nothing is sent or traded. Forwarding stays OFF until the strategy is validated.',
  },
  {
    step: 'recorder_check', check: 'Session recorder', title: 'Session recorder', when: 'from 09:00 (starts itself at 08:50)',
    action: { label: 'Re-check', refresh: true },
    warning: 'The recorder only reads the Orchestrator inbox and writes timing evidence. If it shows no recording after 09:15, start it from the runbook (docs/MONDAY_RUNBOOK.md §12); nothing else is affected.',
  },
];

// Header pills: short words per state; the full detail is in the tooltip and the screen-reader text.
const PILLS = [
  { check: 'Zerodha session', PASS: 'Zerodha live', FAIL: 'Zerodha login needed', UNKNOWN: 'Zerodha ?' },
  { check: 'Services', PASS: 'Services OK', FAIL: 'Service down', UNKNOWN: 'Services ?' },
  { check: 'Trading mode SHADOW', PASS: 'SHADOW', FAIL: null, UNKNOWN: 'Mode ?' },
  { check: 'Telegram forwarding OFF', PASS: 'Forwarding OFF', FAIL: 'Forwarding ON', UNKNOWN: 'Forwarding ?' },
  { check: 'Session recorder', PASS: 'Recorder on', FAIL: 'Recorder stale', UNKNOWN: 'Recorder idle' },
  { check: 'AI analysis (AIAD)', PASS: 'AI ready', FAIL: 'AI off', UNKNOWN: 'AI ?' },
];

const TONE = { PASS: 'good', FAIL: 'bad', UNKNOWN: 'warn' };
const istTime = value => istClock(value);
const istNow = () => istTime(Date.now());

const istDate = value => new Date(new Date(value).getTime() + 5.5 * 3600 * 1000).toISOString().slice(0, 10);

// T-195: the Orchestrator's market session (versioned NSE calendar in config/market_calendar.json) is read
// from GET /api/orchestrator/test-mode (read-only). Returns null when unavailable: the pill then says the
// holiday check is missing instead of guessing.
async function getCalendarSession() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await backendFetch(`${orchestratorBaseUrl()}/api/orchestrator/test-mode`, { cache: 'no-store', signal: controller.signal });
    if (!response.ok) return null;
    const body = await response.json();
    return body?.market_session && body?.as_of ? { session: String(body.market_session), date: istDate(body.as_of) } : null;
  } catch { return null; }
  finally { clearTimeout(timer); }
}

// NSE session state: the clock gives the intraday phase; the exchange calendar (when reachable, for today)
// says whether today is a holiday or an uncertain day. The Zerodha/recorder pills show the real feed.
function marketState(now = new Date(), calendar = null) {
  const ist = new Date(now.getTime() + 5.5 * 3600 * 1000);
  const day = ist.getUTCDay();
  const minutes = ist.getUTCHours() * 60 + ist.getUTCMinutes();
  const session = calendar && calendar.date === ist.toISOString().slice(0, 10) ? calendar.session : null;
  if (session === 'HOLIDAY') return { label: 'Market closed (holiday)', tone: 'neutral', detail: 'NSE holiday (exchange calendar)' };
  if (day === 0 || day === 6) return { label: 'Market closed', tone: 'neutral', detail: 'Weekend' };
  const note = session === null ? 'holidays not checked (exchange calendar unavailable)'
    : session === 'UNKNOWN' ? 'exchange calendar does not confirm today (unverified year or special session)'
      : 'NSE holiday calendar checked';
  const uncertain = session === null || session === 'UNKNOWN';
  if (minutes >= 9 * 60 && minutes < 9 * 60 + 15) return { label: 'Pre-open', tone: 'warn', detail: `09:00-09:15 IST; ${note}` };
  if (minutes >= 9 * 60 + 15 && minutes <= 15 * 60 + 30) return { label: 'Market open', tone: uncertain ? 'warn' : 'good', detail: `09:15-15:30 IST by the clock; ${note}` };
  return { label: 'Market closed', tone: 'neutral', detail: `Outside 09:15-15:30 IST; ${note}` };
}

function localIso(value) {
  // datetime-local has no zone; the operator is in India, so it is IST.
  return value ? `${value}:00+05:30` : '';
}

function nowLocalValue() {
  const ist = new Date(Date.now() + 5.5 * 3600 * 1000);
  return ist.toISOString().slice(0, 16);
}

function Warned({ warning, children }) {
  const id = useId();
  return <span className={styles.warned}>
    {cloneElement(children, { 'aria-describedby': id })}
    <span id={id} role="tooltip" className={styles.tooltip}>{warning}</span>
  </span>;
}

export default function SessionControl() {
  const [today, setToday] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState([]);
  const [noteText, setNoteText] = useState('');
  const [noteCategory, setNoteCategory] = useState('observation');
  const [shot, setShot] = useState({ file: null, receivedAt: nowLocalValue(), symbol: '', note: '' });
  const [message, setMessage] = useState('');
  const [market, setMarket] = useState(() => marketState());
  const fileInput = useRef(null);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const [day, list] = await Promise.all([getSessionToday(), getSessionNotes()]);
      setToday(day); setNotes(list.items || []); setError('');
    } catch (e) { setError(e instanceof Error ? e.message : 'Session status unavailable'); }
    finally { setBusy(false); setMarket(marketState(new Date(), await getCalendarSession())); }
  }, []);

  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]);

  const checks = Object.fromEntries((today?.checks || []).map(c => [c.name, c]));
  const stepStatus = s => {
    const names = Array.isArray(s.check) ? s.check : [s.check];
    const found = names.map(n => checks[n]).filter(Boolean);
    if (!found.length) return { status: 'UNKNOWN', detail: today ? 'Not reported' : 'Checking…' };
    const status = found.some(c => c.status === 'FAIL') ? 'FAIL' : found.every(c => c.status === 'PASS') ? 'PASS' : 'UNKNOWN';
    return { status, detail: found.map(c => c.detail).join(' · ') };
  };

  async function confirm(step) {
    try { await confirmSessionStep(step); setMessage(`Recorded at ${istNow()} IST`); await load(); }
    catch (e) { setMessage(e instanceof Error ? e.message : 'Could not record'); }
  }

  async function saveNote(event) {
    event.preventDefault();
    if (!noteText.trim()) return;
    try { await addSessionNote(noteText.trim(), noteCategory); setNoteText(''); setMessage(`Note saved at ${istNow()} IST`); await load(); }
    catch (e) { setMessage(e instanceof Error ? e.message : 'Note not saved'); }
  }

  async function saveShot(event) {
    event.preventDefault();
    if (!shot.file) return;
    try {
      const base64 = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = () => reject(new Error('Could not read the file'));
        reader.readAsDataURL(shot.file);
      });
      const saved = await addSessionScreenshot({ image_base64: base64, filename: shot.file.name.slice(0, 120), received_at: localIso(shot.receivedAt),
        source: 'LIQUIDE', symbol: shot.symbol.trim(), note: shot.note.trim() });
      setMessage(saved.duplicate ? 'Already saved earlier (same image)' : `Screenshot saved (${saved.sha256_prefix})`);
      setShot({ file: null, receivedAt: nowLocalValue(), symbol: '', note: '' });
      if (fileInput.current) fileInput.current.value = '';
      await load();
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Screenshot not saved'); }
  }

  const passCount = (today?.checks || []).filter(c => c.status === 'PASS').length;
  const meta = today
    ? `${today.date} · ${passCount}/${today.checks.length} checks pass${today.checked_at ? ` · checked ${istTime(today.checked_at)} IST` : ''}`
    : 'Loading…';

  return <main className={styles.page}>
    <PageHeader title="Session control" meta={meta} purpose="Is everything ready for the trading day? Start with the status pills, then the checklist below."
      actions={<IconButton icon="refresh" label="Re-check everything (read-only)" busy={busy} onClick={load} />} />

    <div className={styles.strip}>
      <ul className={styles.pills} aria-label="Session status">
        <li className={styles.pill} data-tone={market.tone} title={market.detail}>
          {market.label}<span className={styles.srOnly}>: {market.detail}</span>
        </li>
        {PILLS.map(p => {
          const c = checks[p.check];
          const status = c?.status || 'UNKNOWN';
          const label = (status === 'FAIL' && !p.FAIL) ? (c?.detail || 'Mode not SHADOW') : p[status];
          const detail = c?.detail || (today ? 'Not reported' : 'Checking…');
          return <li key={p.check} className={styles.pill} data-tone={TONE[status]} title={`${p.check}: ${detail}`}>
            {label}<span className={styles.srOnly}>: {detail}</span>
          </li>;
        })}
      </ul>
      <p className={styles.notice}>Read-only: never changes mode, approvals or Telegram; never places orders.</p>
    </div>

    {error && <p role="alert" className={styles.error}>{error}</p>}
    {message && <p role="status" className={styles.message}>{message}</p>}

    <div className={styles.layout}>
      <div className={styles.column}>
        <section aria-labelledby="pre-open-title" className={styles.panel}>
          <h2 id="pre-open-title" className={styles.panelTitle}>Pre-open checklist</h2>
          <ol className={styles.checklist}>
            {STEPS.map(s => {
              const { status, detail } = stepStatus(s);
              const confirmed = today?.confirmations?.[s.step];
              return <li key={s.step} className={styles.row}>
                <span className={styles.state} data-tone={TONE[status]}>{status === 'UNKNOWN' ? '?' : status}</span>
                <div className={styles.text}>
                  <strong>{s.title}</strong>
                  <span className={styles.desc} title={`${detail} · ${s.when}`}>{detail} <span className={styles.when}>· {s.when}</span></span>
                </div>
                <div className={styles.rowActions}>
                  <Warned warning={s.warning}>
                    {s.action.href
                      ? <Link className={styles.button} href={s.action.href}>{s.action.label}</Link>
                      : <button type="button" className={styles.button} onClick={load} disabled={busy}>{s.action.label}</button>}
                  </Warned>
                  <Warned warning="Records that you checked this step at the current time. It does not change anything in the system.">
                    <button type="button" className={styles.confirm} data-done={confirmed ? 'true' : undefined} onClick={() => confirm(s.step)}>
                      {confirmed ? `Done ${istTime(confirmed.confirmed_at)}` : 'Mark done'}
                    </button>
                  </Warned>
                </div>
              </li>;
            })}
          </ol>

          <details className={styles.fold}>
            <summary>
              <span className={styles.foldTitle}>Notes</span>
              <span className={styles.foldDesc}>Wrong price, stale pill, missing alert… time is added for you</span>
              <span className={styles.count}>{notes.length}</span>
            </summary>
            <form onSubmit={saveNote} className={styles.inlineForm}>
              <select value={noteCategory} onChange={e => setNoteCategory(e.target.value)} aria-label="Note category">
                {['observation', 'price', 'alert', 'ai', 'system', 'other'].map(c => <option key={c}>{c}</option>)}
              </select>
              <input aria-label="Note text" maxLength={2000} value={noteText} onChange={e => setNoteText(e.target.value)} placeholder="What did you see?" required />
              <Warned warning="Saved as session evidence for the after-market review. Do not paste passwords, tokens or account numbers.">
                <button type="submit" className={styles.button}>Save</button>
              </Warned>
            </form>
            {notes.length > 0 && <ol className={styles.list}>
              {notes.slice().reverse().slice(0, 20).map((n, i) => <li key={i}><time>{istTime(n.recorded_at)}</time> <b>{n.category}</b> {n.text}</li>)}
            </ol>}
          </details>

          <details className={styles.fold}>
            <summary>
              <span className={styles.foldTitle}>Liquide screenshots</span>
              <span className={styles.foldDesc}>Save each alert as it arrives, with the time received</span>
              <span className={styles.count}>{today ? today.screenshots : '–'}</span>
            </summary>
            <form onSubmit={saveShot} className={styles.shotForm}>
              <label className={styles.wide}>Image (PNG/JPEG)<input ref={fileInput} type="file" accept="image/png,image/jpeg" required onChange={e => setShot(v => ({ ...v, file: e.target.files?.[0] || null }))} /></label>
              <label>Received (IST)<input type="datetime-local" value={shot.receivedAt} onChange={e => setShot(v => ({ ...v, receivedAt: e.target.value }))} required /></label>
              <label>Symbol<input maxLength={40} value={shot.symbol} placeholder="optional" onChange={e => setShot(v => ({ ...v, symbol: e.target.value }))} /></label>
              <label className={styles.wide}>Note<input maxLength={1000} value={shot.note} placeholder="optional" onChange={e => setShot(v => ({ ...v, note: e.target.value }))} /></label>
              <Warned warning="Stored on this machine only, hashed, as comparison evidence — not a verified trade. Crop out your name, phone number, account or portfolio details before saving.">
                <button type="submit" className={styles.button}>Save screenshot</button>
              </Warned>
            </form>
          </details>
        </section>
      </div>

      <div className={styles.column}>
        <ManualTradeJournal session={today?.date} />
      </div>
    </div>
  </main>;
}
