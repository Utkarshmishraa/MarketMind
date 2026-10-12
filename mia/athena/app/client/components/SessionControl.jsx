'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { addSessionNote, addSessionScreenshot, backendFetch, confirmSessionStep, getBatchHealth, getSessionNotes, getSessionToday } from '@/lib/api-client';
import { orchestratorBaseUrl } from '@/lib/backend-transport';
import PageHeader from './ui/PageHeader';
import styles from './SessionControl.module.css';
import WarningTooltip from './ui/WarningTooltip';
import {istClock} from '@/lib/ist-format';
import {loadSettingsOverview} from '@/lib/settings-overview';
import {ALERT_CAP_PATH, READ_ONLY_TEXT, alertCapBody, buildControls} from '@/lib/session-controls';
import {markRefreshed, useMiaRefresh} from '@/lib/mia-refresh';

// 6 Oct (UI review): Session control is the CONTROL MANAGER: one row per feature/service (state, what it affects,
// where it is changed) plus the pre-open checklist and session evidence. Trade details live on Personal trades.
// T-385: one real control (alerts shown per day, existing display-only endpoint); every other switch is READ-ONLY and
// says why: a safe default (SHADOW, forwarding OFF, observe-only engine) or no safe endpoint. None is added here.
// The page name, clock, market session and refresh live in the app header; this page subscribes to 'mia-refresh'.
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

const TONE = { PASS: 'good', FAIL: 'bad', UNKNOWN: 'warn' };
const istTime = value => istClock(value);
const SWITCH_TEXT = { on: 'ON', off: 'OFF', unknown: '?' };

async function getJson(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 6000);
  try {
    const response = await backendFetch(url, { cache: 'no-store', signal: controller.signal });
    return response.ok ? await response.json() : null;
  } catch { return null; }
  finally { clearTimeout(timer); }
}

function localIso(value) {
  // datetime-local has no zone; the operator is in India, so it is IST.
  return value ? `${value}:00+05:30` : '';
}

function nowLocalValue() {
  const ist = new Date(Date.now() + 5.5 * 3600 * 1000);
  return ist.toISOString().slice(0, 16);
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
  const [sources, setSources] = useState({});
  const [remoteViewer, setRemoteViewer] = useState(null);
  const [alertCap, setAlertCap] = useState(undefined);   // undefined = loading, null = unreadable
  const [capSaving, setCapSaving] = useState(false);
  const fileInput = useRef(null);

  // T-385: each source is read on its own, so one failing read (e.g. the session notes) no longer blanks every control;
  // the failing part is named in the alert instead.
  const load = useCallback(async () => {
    setBusy(true);
    const failed = [];
    const soft = (promise, name, fallback = null) => promise.catch((e) => { failed.push(`${name}: ${e instanceof Error ? e.message : 'unavailable'}`); return fallback; });
    try {
      const base = orchestratorBaseUrl();
      const [day, list, overview, testMode, engine, batch, cap] = await Promise.all([
        soft(getSessionToday(), 'Session checks'), soft(getSessionNotes(), 'Session notes', { items: [] }),
        loadSettingsOverview().catch(() => null),
        getJson(`${base}/api/orchestrator/test-mode`),
        getJson(`${base}/api/orchestrator/signal-engine`),
        getBatchHealth().catch(() => null),
        getJson(`${base}${ALERT_CAP_PATH}`),
      ]);
      if (day) setToday(day);
      setNotes(list?.items || []); setSources({ overview, testMode, engine, batch }); setAlertCap(cap);
      setError(failed.join(' · '));
      markRefreshed();
    } catch (e) { setError(e instanceof Error ? e.message : 'Session status unavailable'); }
    finally { setBusy(false); }
  }, []);

  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]);
  useEffect(() => setRemoteViewer(!['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)), []);
  useMiaRefresh(load);
  const controls = buildControls({ ...sources, today, remoteViewer, alertCap });

  // T-385: the one writable control. Existing endpoint (Orchestrator ui-prefs); phone sessions are refused by the
  // LAN gate (read-only until HTTPS) and the refusal is shown, never hidden.
  async function saveAlertCap(selected) {
    setCapSaving(true);
    try {
      const response = await backendFetch(`${orchestratorBaseUrl()}${ALERT_CAP_PATH}`, {
        method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(alertCapBody(selected)),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : `Not saved (HTTP ${response.status})`);
      setAlertCap(body); setMessage(body?.value == null ? 'Alerts per day: no cap' : `Alerts per day: ${body.value}`);
    } catch (e) {
      setMessage(e instanceof Error ? `Alerts per day not changed: ${e.message}` : 'Alerts per day not changed');
    } finally { setCapSaving(false); }
  }

  const checks = Object.fromEntries((today?.checks || []).map(c => [c.name, c]));
  const stepStatus = s => {
    const names = Array.isArray(s.check) ? s.check : [s.check];
    const found = names.map(n => checks[n]).filter(Boolean);
    if (!found.length) return { status: 'UNKNOWN', detail: today ? 'Not reported' : 'Checking…' };
    const status = found.some(c => c.status === 'FAIL') ? 'FAIL' : found.every(c => c.status === 'PASS') ? 'PASS' : 'UNKNOWN';
    return { status, detail: found.map(c => c.detail).join(' · ') };
  };

  async function confirm(step) {
    try { await confirmSessionStep(step); setMessage('Recorded'); await load(); }
    catch (e) { setMessage(e instanceof Error ? e.message : 'Could not record'); }
  }

  async function saveNote(event) {
    event.preventDefault();
    if (!noteText.trim()) return;
    try { await addSessionNote(noteText.trim(), noteCategory); setNoteText(''); setMessage('Note saved'); await load(); }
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
  const meta = today ? `${passCount}/${today.checks.length} checks pass` : 'Loading…';

  return <main className={styles.page}>
    <PageHeader title="Session control" meta={meta}
      purpose="The control manager: every feature switch with what it affects and where it is changed, then the pre-open checklist. Only the alerts-per-day display cap can be changed here; nothing here changes a mode, an approval or Telegram, and nothing places orders." />

    {error && <p role="alert" className={styles.error}>{error}</p>}
    {message && <p role="status" className={styles.message}>{message}</p>}

    <div className={styles.layout}>
      <section aria-labelledby="controls-title" className={`${styles.panel} ${styles.controlsPanel}`}>
        <h2 id="controls-title" className={styles.panelTitle}>Controls</h2>
        <p className={styles.controlsNote}>Only rows with a safe existing route have a real control. The rest are read-only and say why; SHADOW mode, Telegram forwarding and the signal engine are never switched from a browser.</p>
        <ul className={styles.controls}>
          {controls.map(c => <li key={c.id} className={styles.control} data-control={c.id} data-writable={c.writable ? 'true' : undefined}>
            {c.writable
              ? <label className={styles.capControl}>
                  <span className={styles.srOnly}>{c.name}</span>
                  <select value={c.selected} disabled={capSaving} onChange={e => saveAlertCap(e.target.value)}
                    title="Saved for every device. Display only: nothing is approved, sent or ordered.">
                    {c.choices.map(v => <option key={v || 'none'} value={v}>{v ? `${v}/day` : 'No cap'}</option>)}
                  </select>
                </label>
              : <span className={styles.stateTag} data-state={c.state} role="img" aria-label={`${c.name}: ${SWITCH_TEXT[c.state]} (read-only)`}
                  title={READ_ONLY_TEXT[c.readOnly] || 'Read-only'}>{SWITCH_TEXT[c.state]}</span>}
            <div className={styles.controlText}>
              <strong>{c.name}{c.link ? <> · <Link href={c.link}>open</Link></> : null}</strong>
              <span className={styles.controlValue} title={c.detail || c.value}>{c.value}</span>
              <span className={styles.controlMeta}><b>Affects</b> {c.affects}</span>
              <span className={styles.controlMeta}><b>Change</b> {c.change}</span>
              {c.readOnly ? <span className={styles.readOnlyNote}>{READ_ONLY_TEXT[c.readOnly]}</span> : null}
            </div>
          </li>)}
        </ul>
      </section>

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
                  <WarningTooltip className={styles.warned} tooltipClassName={styles.tooltip} warning={s.warning}>
                    {s.action.href
                      ? <Link className={styles.button} href={s.action.href}>{s.action.label}</Link>
                      : <button type="button" className={styles.button} onClick={load} disabled={busy}>{s.action.label}</button>}
                  </WarningTooltip>
                  <WarningTooltip className={styles.warned} tooltipClassName={styles.tooltip} warning="Records that you checked this step at the current time. It does not change anything in the system.">
                    <button type="button" className={styles.confirm} data-done={confirmed ? 'true' : undefined} onClick={() => confirm(s.step)}>
                      {confirmed ? `Done ${istTime(confirmed.confirmed_at)}` : 'Mark done'}
                    </button>
                  </WarningTooltip>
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
              <WarningTooltip className={styles.warned} tooltipClassName={styles.tooltip} warning="Saved as session evidence for the after-market review. Do not paste passwords, tokens or account numbers.">
                <button type="submit" className={styles.button}>Save</button>
              </WarningTooltip>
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
              <WarningTooltip className={styles.warned} tooltipClassName={styles.tooltip} warning="Stored on this machine only, hashed, as comparison evidence — not a verified trade. Crop out your name, phone number, account or portfolio details before saving.">
                <button type="submit" className={styles.button}>Save screenshot</button>
              </WarningTooltip>
            </form>
          </details>
        </section>
      </div>
    </div>
  </main>;
}
