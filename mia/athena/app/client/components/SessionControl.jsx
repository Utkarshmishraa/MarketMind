'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { addSessionNote, addSessionScreenshot, confirmSessionStep, getSessionNotes, getSessionToday } from '@/lib/api-client';
import PageHeader from './ui/PageHeader';
import IconButton from './ui/IconButton';
import styles from './SessionControl.module.css';

// One place for everything the operator does on a market day. Each action states its warning in a
// tooltip (hover or keyboard focus) and in plain text, so nothing is clicked without knowing the effect.
const STEPS = [
  {
    step: 'zerodha_login', check: 'Zerodha session', title: 'Log in to Zerodha', when: 'Before 09:15 IST, every market day',
    action: { label: 'Open Settings → Connect Zerodha', href: '/settings' },
    warning: 'Logs in for live market data only. MIA never places, modifies or cancels orders. Never share the login link or token; the token expires every day.',
  },
  {
    step: 'health_check', check: 'Services', title: 'Run the health check', when: 'Before 09:15 and after any restart',
    action: { label: 'Re-check now', refresh: true },
    warning: 'Read-only: it only asks each service whether it is running. A FAIL here means wait or restart (wsl -u root -- marketmind restart); do not trade on stale data.',
  },
  {
    step: 'mode_check', check: ['Trading mode SHADOW', 'Telegram forwarding OFF'], title: 'Confirm SHADOW mode and forwarding OFF', when: 'Before 09:15',
    action: { label: 'Open Orchestrator', href: '/orchestrator' },
    warning: 'This page only shows the state; it cannot change it. SHADOW means signals are recorded, nothing is sent or traded. Turning forwarding on sends alerts to Telegram and stays OFF until the strategy is validated.',
  },
  {
    step: 'recorder_check', check: 'Session recorder', title: 'Check the session recorder', when: 'From 09:00 (it starts by itself at 08:50)',
    action: { label: 'Re-check now', refresh: true },
    warning: 'The recorder only reads the Orchestrator inbox and writes timing evidence. If it shows no recording after 09:15, start it from the runbook (docs/MONDAY_RUNBOOK.md §12); nothing else is affected.',
  },
];

const TONE = { PASS: styles.pass, FAIL: styles.fail, UNKNOWN: styles.unknown };
const istNow = () => new Date().toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' });

function localIso(value) {
  // datetime-local has no zone; the operator is in India, so it is IST.
  return value ? `${value}:00+05:30` : '';
}

function nowLocalValue() {
  const ist = new Date(Date.now() + 5.5 * 3600 * 1000);
  return ist.toISOString().slice(0, 16);
}

function Warned({ warning, children }) {
  return <span className={styles.warned} tabIndex={-1}>{children}<span role="tooltip" className={styles.tooltip}>⚠ {warning}</span></span>;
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
  const fileInput = useRef(null);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const [day, list] = await Promise.all([getSessionToday(), getSessionNotes()]);
      setToday(day); setNotes(list.items || []); setError('');
    } catch (e) { setError(e instanceof Error ? e.message : 'Session status unavailable'); }
    finally { setBusy(false); }
  }, []);

  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]);

  const checks = Object.fromEntries((today?.checks || []).map(c => [c.name, c]));
  const stepStatus = s => {
    const names = Array.isArray(s.check) ? s.check : [s.check];
    const found = names.map(n => checks[n]).filter(Boolean);
    if (!found.length) return { status: 'UNKNOWN', detail: 'Not checked yet' };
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
    const base64 = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => reject(new Error('Could not read the file'));
      reader.readAsDataURL(shot.file);
    });
    try {
      const saved = await addSessionScreenshot({ image_base64: base64, filename: shot.file.name.slice(0, 120), received_at: localIso(shot.receivedAt),
        source: 'LIQUIDE', symbol: shot.symbol.trim(), note: shot.note.trim() });
      setMessage(saved.duplicate ? 'Already saved earlier (same image)' : `Screenshot saved (${saved.sha256_prefix})`);
      setShot({ file: null, receivedAt: nowLocalValue(), symbol: '', note: '' });
      if (fileInput.current) fileInput.current.value = '';
      await load();
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Screenshot not saved'); }
  }

  const passCount = (today?.checks || []).filter(c => c.status === 'PASS').length;
  return <main className={styles.page}>
    <PageHeader title="Session control" meta={today ? `${today.date} · ${passCount}/${today.checks.length} checks pass` : 'Loading…'}
      actions={<IconButton icon="refresh" label="Re-check everything (read-only)" busy={busy} onClick={load} />} />
    <p className={styles.notice}>This page never changes trading mode, approvals or Telegram forwarding, and never places orders. It shows the state, records your confirmations and keeps your notes and reference screenshots as evidence.</p>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {message && <p role="status" className={styles.message}>{message}</p>}

    <section aria-label="Pre-open checklist" className={styles.steps}>
      {STEPS.map(s => {
        const { status, detail } = stepStatus(s);
        const confirmed = today?.confirmations?.[s.step];
        return <article key={s.step} className={styles.step}>
          <header>
            <span className={`${styles.pill} ${TONE[status]}`}>{status}</span>
            <h2>{s.title}</h2>
            <small>{s.when}</small>
          </header>
          <p className={styles.detail}>{detail}</p>
          <div className={styles.actions}>
            <Warned warning={s.warning}>
              {s.action.href
                ? <Link className={styles.button} href={s.action.href}>{s.action.label}</Link>
                : <button type="button" className={styles.button} onClick={load} disabled={busy}>{s.action.label}</button>}
            </Warned>
            <Warned warning="Records that you checked this step at the current time. It does not change anything in the system.">
              <button type="button" className={styles.secondary} onClick={() => confirm(s.step)}>
                {confirmed ? `Confirmed ${new Date(confirmed.confirmed_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' })}` : 'I have done this'}
              </button>
            </Warned>
          </div>
          <p className={styles.warning}>⚠ {s.warning}</p>
        </article>;
      })}
    </section>

    <div className={styles.columns}>
      <section aria-label="Session notes" className={styles.card}>
        <h2>Note something odd</h2>
        <p className={styles.hint}>Wrong price, stale pill, missing or duplicate alert, AI status ERROR… The time is added for you.</p>
        <form onSubmit={saveNote} className={styles.form}>
          <select value={noteCategory} onChange={e => setNoteCategory(e.target.value)} aria-label="Category">
            {['observation', 'price', 'alert', 'ai', 'system', 'other'].map(c => <option key={c}>{c}</option>)}
          </select>
          <textarea rows={3} maxLength={2000} value={noteText} onChange={e => setNoteText(e.target.value)} placeholder="What did you see?" required />
          <Warned warning="Saved as session evidence for the after-market review. Do not paste passwords, tokens or account numbers.">
            <button type="submit" className={styles.button}>Save note</button>
          </Warned>
        </form>
        <ol className={styles.list}>
          {notes.slice().reverse().slice(0, 20).map((n, i) => <li key={i}><time>{new Date(n.recorded_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' })}</time> <b>{n.category}</b> {n.text}</li>)}
        </ol>
      </section>

      <section aria-label="Liquide screenshots" className={styles.card}>
        <h2>Liquide alert screenshot</h2>
        <p className={styles.hint}>Save each Liquide alert as soon as it arrives, with the time you received it. {today ? `${today.screenshots} saved today.` : ''}</p>
        <form onSubmit={saveShot} className={styles.form}>
          <input ref={fileInput} type="file" accept="image/png,image/jpeg" required onChange={e => setShot(v => ({ ...v, file: e.target.files?.[0] || null }))} />
          <label>Received at (IST)<input type="datetime-local" value={shot.receivedAt} onChange={e => setShot(v => ({ ...v, receivedAt: e.target.value }))} required /></label>
          <label>Symbol (optional)<input maxLength={40} value={shot.symbol} onChange={e => setShot(v => ({ ...v, symbol: e.target.value }))} /></label>
          <label>Note (optional)<input maxLength={1000} value={shot.note} onChange={e => setShot(v => ({ ...v, note: e.target.value }))} /></label>
          <Warned warning="Stored on this machine only, hashed, as comparison evidence — not a verified trade. Crop out your name, phone number, account or portfolio details before saving.">
            <button type="submit" className={styles.button}>Save screenshot</button>
          </Warned>
        </form>
      </section>
    </div>
  </main>;
}
