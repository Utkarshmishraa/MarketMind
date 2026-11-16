'use client';
// T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): System › Logs ›
// Whole day. Every container's full docker log (both stacks, the collector too), as the host watchdog copied it line for
// line (deploy/docker/log_copy.py, kept 14 days, redacted), read through hooks/useDayLog: pick a day, a service and an
// hour; the newest lines come last; "Older lines" pages back inside the hour; a search filters the hour. Read only.
import {useEffect, useState} from 'react';
import {useDayLog, DAY_LOG_POLL_MS} from '@/hooks/useDayLog';
import {dayWord, hourWord, plainLogText, serviceWord, sizeWord} from './logs-model.js';
import styles from './Logs.module.css';

const SEARCH_WAIT_MS = 400;

export default function DayLog() {
  const [day, setDay] = useState('');
  const [service, setService] = useState('');
  const [hour, setHour] = useState('');
  const [pages, setPages] = useState([]);   // the `before` of each older page opened, newest first
  const [typed, setTyped] = useState('');
  const [q, setQ] = useState('');
  const [raw, setRaw] = useState(false);   // UI refinement L4: plain sentences first, the raw lines behind a switch
  useEffect(() => {
    const timer = setTimeout(() => setQ(typed.trim()), SEARCH_WAIT_MS);
    return () => clearTimeout(timer);
  }, [typed]);
  const before = pages.length ? pages[pages.length - 1] : null;
  const read = useDayLog({day, service, hour, before, q});
  const body = read.data && Array.isArray(read.data.lines) ? read.data : null;
  const choose = (setter) => (e) => { setter(e.target.value); setPages([]); };

  if (read.isError) return <p className={styles.empty} data-testid="day-log-error">Not read: {String(read.error?.message || 'unreachable')}</p>;
  if (!body) return <p className={styles.empty} data-testid="day-log-loading">Reading the whole-day logs…</p>;
  if (!body.available || !body.days.length) {
    return <p className={styles.empty} data-testid="day-log-empty">No whole-day copy yet: the host watchdog writes one every
      minute once it runs this version.</p>;
  }
  const lines = body.lines;
  return <div data-testid="day-log">
    <div className={styles.bar} role="search" aria-label="Whole day filters">
      <label>Day <select value={body.day || ''} onChange={(e) => { setDay(e.target.value); setService(''); setHour(''); setPages([]); }} aria-label="Day">
        {body.days.map((d) => <option key={d} value={d}>{dayWord(d, body.today)}</option>)}
      </select></label>
      <label>Service <select value={body.service || ''} onChange={(e) => { setService(e.target.value); setHour(''); setPages([]); }} aria-label="Whole day service">
        {body.services.map((s) => <option key={s} value={s}>{serviceWord(s)}</option>)}
      </select></label>
      <label>Hour (IST) <select value={body.hour || ''} onChange={choose(setHour)} aria-label="Hour">
        {body.hours.map((h) => <option key={h.hour} value={h.hour}>{`${hourWord(h.hour)} · ${sizeWord(h.bytes)}`}</option>)}
      </select></label>
      <input type="search" className={styles.search} placeholder="Search this hour" value={typed}
        onChange={(e) => { setTyped(e.target.value); setPages([]); }} aria-label="Search the whole-day log" />
      <span className={styles.barEnd}>{before == null ? `Newest lines last · refreshes every ${DAY_LOG_POLL_MS / 1000} s` : 'An older page (not refreshed)'}</span>
    </div>
    {lines.length ? <p className={styles.more}><button type="button" className={styles.link} aria-pressed={raw} data-testid="day-log-raw"
      onClick={() => setRaw((x) => !x)}>{raw ? 'Plain sentences' : 'Raw lines'}</button></p> : null}
    {lines.length ? (raw ? <pre className={styles.dayLines} data-testid="day-log-lines">{lines.join('\n')}</pre>
      : <ol className={styles.dayPlain} data-testid="day-log-plain">{lines.map((l, i) => <li key={i}>{plainLogText(l, body.service)}</li>)}</ol>)
      : <p className={styles.empty} data-testid="day-log-none">{body.q ? 'No line of this hour holds that text.' : 'No lines in this hour.'}</p>}
    <p className={styles.more}>
      {body.before ? <button type="button" className={styles.link} onClick={() => setPages([...pages, body.before])}
        data-testid="day-log-older">Older lines</button> : 'The start of this hour.'}
      {pages.length ? <> · <button type="button" className={styles.link} onClick={() => setPages([])}>Back to the newest</button></> : null}
    </p>
  </div>;
}
