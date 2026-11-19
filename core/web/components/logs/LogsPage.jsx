'use client';
// T-3414 (owner 12 Nov 2026: "no single source to check entire systems logs at one place"): System › Logs. Every
// service's warnings, errors and key events (job start / result / failure, Kite state changes, capture warnings), the
// host watchdog's incidents, deploys and restarts, from the ONE read GET /api/ideas/operations/logs
// (core/ideas/operations_logs.py) through hooks/useLogs (refreshes every 15 s).
//   KPI strip  needs you (alerts), incidents, warnings, services needing you, lines in the window (T-3807: the three
//              owner levels, the same words every row shows)
//   bar        window (last 15 min / last hour / today / custom), service, level, search
//   cards      Incidents and Needs you pinned first (act now) · By service (counts; a name filters) · All lines, newest
//              first (each row opens to its data) · Whole day (T-3477: every container's full docker log, by day,
//              service and hour; components/logs/DayLog.jsx) · What is not collected here
// Read only: nothing on this page changes a service.
import {useEffect, useMemo, useState} from 'react';
import DayLog from './DayLog';
import {PageLayout, Chip} from '@/components/ui';
import {useLogs, LOGS_POLL_MS} from '@/hooks/useLogs';
import {istClock} from '@/lib/ist-format.js';
import {DEFAULT_LEVEL, LEVEL_CHOICES, WINDOWS, countRows, customReady, foldRepeats, levelTitle, levelTone, levelWord, logKpis, repeatWords, rowFacts, rowLevel, rowText, rowTime,
  searchWord, serviceWord} from './logs-model.js';
import styles from './Logs.module.css';

const SEARCH_WAIT_MS = 400;

/** UI refinement L5: what this page does not collect, as the page help line of the line list. */
export const notCollectedHelp = (list) => {
  const items = Array.isArray(list) ? list : [];
  return items.length ? `Not collected here: ${items.map((n) => `${serviceWord(n.service)} (${n.why})`).join('; ')}.` : 'Every service’s lines are collected here.';
};

export function LogRow({row, now, group = null}) {
  const {facts, fields, traceback} = rowFacts(row);
  const repeat = repeatWords(group, now);
  return <li className={styles.row} data-testid="log-row" data-level={rowLevel(row)} data-service={row.service} data-count={group?.count || 1}>
    <details>
      <summary className={styles.summary}>
        <span className={styles.time}>{rowTime(row.at, now)}</span>
        <Chip tone={levelTone(rowLevel(row))}>{levelWord(rowLevel(row))}</Chip>
        <span className={styles.service}>{serviceWord(row.service)}</span>
        <span className={styles.text}>{rowText(row)}</span>
        {repeat ? <span className={styles.time} data-testid="log-row-repeat">{repeat}</span> : null}
      </summary>
      <div className={styles.detail} data-testid="log-row-detail">
        <dl className={styles.facts}>
          {[...facts, ...fields].map(([k, v], i) => <div key={`${k}-${i}`}><dt>{k}</dt><dd>{v}</dd></div>)}
        </dl>
        {traceback ? <pre className={styles.trace}>{traceback}</pre> : null}
      </div>
    </details>
  </li>;
}

/** T-3640: identical consecutive lines show as one row with their count and time span (foldRepeats). */
export function LogList({rows, empty, now, testId}) {
  if (!rows.length) return <p className={styles.empty} data-testid={`${testId}-empty`}>{empty}</p>;
  return <ul className={styles.list} data-testid={testId}>{foldRepeats(rows).map((g, i) => <LogRow key={`${g.row.id}-${i}`} row={g.row} group={g} now={now} />)}</ul>;
}

export default function LogsPage() {
  const [win, setWin] = useState('1h');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [service, setService] = useState('');
  const [level, setLevel] = useState(DEFAULT_LEVEL);   // UI refinement L3, T-3807: warnings and alerts first
  const [typed, setTyped] = useState('');
  const [q, setQ] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => setQ(typed.trim()), SEARCH_WAIT_MS);
    return () => clearTimeout(timer);
  }, [typed]);
  const custom = win === 'custom';
  const ready = !custom || customReady(from, to);
  const filters = useMemo(() => (custom && ready ? {since: from, until: to} : {since: custom ? '1h' : win})
    , [custom, ready, from, to, win]);
  const read = useLogs({...filters, service, level, q});
  const body = read.data;
  const now = Date.now();

  const services = useMemo(() => countRows(body?.counts), [body]);
  const pinned = body?.pinned || {};
  const items = Array.isArray(body?.items) ? body.items : [];
  const incidents = Array.isArray(pinned.incidents) ? pinned.incidents : [];
  const alerts = Array.isArray(pinned.alerts) ? pinned.alerts : [];

  const bar = <div className={styles.bar} role="search" aria-label="Log filters" data-testid="logs-filters">
    <span className={styles.seg} role="group" aria-label="Time window">
      {WINDOWS.map((w) => <button key={w.id} type="button" className="ui-btn" aria-pressed={win === w.id}
        onClick={() => setWin(w.id)}>{w.label}</button>)}
    </span>
    {custom ? <span className={styles.custom}>
      <label>From <input type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From (IST)" /></label>
      <label>To <input type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)} aria-label="To (IST)" /></label>
      {!ready ? <span className={styles.hint}>Pick both times, the start first (IST). Showing the last hour.</span> : null}
    </span> : null}
    <label>Service <select value={service} onChange={(e) => setService(e.target.value)} aria-label="Service">
      <option value="">Every service</option>
      {(body?.services || []).map((s) => <option key={s} value={s}>{serviceWord(s)}</option>)}
    </select></label>
    <label>Show <select value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Level">
      {LEVEL_CHOICES.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
    </select></label>
    <input type="search" className={styles.search} placeholder="Search words, job, symbol, error" value={typed}
      onChange={(e) => setTyped(e.target.value)} aria-label="Search the logs" />
    <span className={styles.barEnd} data-testid="logs-refresh">
      {read.isError ? <Chip tone="crit">Not read: {String(read.error?.message || 'unreachable')}</Chip>
        : `Refreshes every ${LOGS_POLL_MS / 1000} s${read.dataUpdatedAt ? ` · read ${istClock(read.dataUpdatedAt, true)}` : ''}`}
    </span>
  </div>;

  const cards = !body ? [] : [
    {id: 'incidents', title: 'Incidents', urgency: 'act', calm: incidents.length === 0, count: pinned.incidents_total ?? incidents.length,
      chip: incidents.length ? <Chip tone="crit">{pinned.incidents_total} in window</Chip> : <Chip tone="ok">none</Chip>,
      body: <LogList rows={incidents} now={now} testId="logs-incidents" empty="The host watchdog found no problem in this window." />},
    {id: 'alerts', title: 'Needs you', urgency: 'act', calm: alerts.length === 0, count: pinned.alerts_total ?? alerts.length,
      chip: alerts.length ? <Chip tone="crit">{pinned.alerts_total} in window</Chip> : <Chip tone="ok">none</Chip>,
      body: <LogList rows={alerts} now={now} testId="logs-alerts" empty="Nothing in this window needs you." />},
    {id: 'by-service', title: 'By service', urgency: 'watch', calm: !services.some((s) => s.alerts || s.warnings), count: services.length,
      ...(searchWord(body) ? {chip: <Chip tone="info">not filtered</Chip>, help: `${searchWord(body)}.`} : {}),
      body: services.length ? <table className={styles.counts} data-testid="logs-counts">
        <thead><tr><th>Service</th><th>Needs you</th><th>Warnings</th><th>Info</th></tr></thead>
        <tbody>{services.map((s) => <tr key={s.service} data-service={s.service}>
          <td><button type="button" className={styles.link} aria-pressed={service === s.service}
            onClick={() => setService(service === s.service ? '' : s.service)} title="Show only this service">{s.name}</button></td>
          <td>{s.alerts}</td><td>{s.warnings}</td><td>{s.info}</td></tr>)}</tbody>
      </table> : <p className={styles.empty}>Nothing logged in this window.</p>},
    // T-3477: every container's full docker log, a day at a time (the host watchdog's copy, 14 days). T-3640 (owner 15 Nov
    // 2026: the long line list beside an empty right half): the whole day (two columns) comes before the line list (one),
    // so the long list stacks in its own column and the masonry fills the rest
    // UI refinement L5: the line list is the page's main content: two columns wide, its long list scrolls inside the card
    // (X3), and what is not collected here is the page help, not a card
    {id: 'lines', title: levelTitle(level), urgency: 'info', w: 2, scroll: true, count: body.matched ?? items.length,
      help: notCollectedHelp(body.not_collected),
      body: <>
        <LogList rows={items} now={now} testId="logs-lines" empty="No line matches these filters in this window." />
        {body.matched > items.length ? <p className={styles.more}>{body.matched - items.length} older lines not shown: narrow the window or search.</p> : null}
        {body.truncated ? <p className={styles.more}>This window is busy: only its newest lines were read.</p> : null}
      </>},
    {id: 'whole-day', title: 'Whole day', urgency: 'info', w: 2, scroll: true, body: <DayLog />},
  ];

  return <main data-page="system-logs" data-testid="logs-page">
    <h1 className="ui-sr">System · Logs</h1>
    {read.isLoading && !body ? <p className={styles.empty} data-testid="logs-loading">Reading the logs…</p> : null}
    <PageLayout label="System · Logs" kpis={logKpis(body)} top={bar} cards={cards} />
  </main>;
}
