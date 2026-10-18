'use client';
// T-1049 (owner 18 Oct: "I still don't see how I can verify this on UI"): replay one recorded day through the idea
// engine and the one alert service, then show every alert the service raised next to what the written rules expect.
// Test / historical replay only (temporary databases, recorded bars); nothing here approves, sizes or orders a trade.
import { useCallback, useEffect, useRef, useState } from 'react';
import { getReplayCheck, startReplayCheck } from '@/lib/api-client';
import styles from './BacktestFamilies.module.css';

const VERDICT = {
  MATCH: 'Matches the rules', 'SUPPRESSED-AS-EXPECTED': 'Held back, as the rules say', 'NO-ALERT-AS-EXPECTED': 'No alert, as the rules say',
  MISSING: 'Missing alert', UNEXPECTED: 'Alert the rules do not expect', MISMATCH: 'Different tier, expiry or state',
};
const DECISION = {
  FIRED: 'Alert', REFIRED: 'Alert again', ESCALATED: 'Alert, raised higher', REFRESHED: 'Updated, no new alert',
  SUPPRESSED: 'Held back (cooldown)', WITHDRAWN_THIN: 'Watch only (thin market)', NOT_ALERT: 'No alert',
};
const BAD = new Set(['MISSING', 'UNEXPECTED', 'MISMATCH']);
const decision = (d, tier) => `${DECISION[d] || d || 'unknown'}${tier && d !== 'NOT_ALERT' ? ` · ${tier}` : ''}`;
const clock = t => (String(t || '').match(/\d{2}:\d{2}/) || ['unknown'])[0];
const dayName = d => {
  const at = new Date(`${d}T12:00:00+05:30`);
  return Number.isNaN(at.getTime()) ? d : at.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' });
};
const duration = s => (s == null ? null : s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
// T-1054: how each replayed idea ended, wins and losses alike; an idea still open when the data ends says so
const OUTCOME = {
  TARGET_HIT: 'Target hit', TARGET_1_HIT: 'Target 1 hit', TARGET_2_HIT: 'Target 2 hit', TARGET_3_HIT: 'Target 3 hit', STOP_HIT: 'Stop hit',
  TRAILING_STOP_HIT: 'Trailing stop hit', TIME_EXIT: 'Time exit', EXPIRY_EXIT: 'Expiry exit', PLAN_EXIT: 'Plan exit', CONVERTED: 'Converted',
  IDEA_EXPIRED: 'Expired', IDEA_CANCELLED: 'Cancelled', IDEA_WITHDRAWN: 'Withdrawn', UNDERLYING_INVALIDATION: 'Invalidated',
  OPEN_AT_END: 'Still open when the day ended (result unknown)',
};
const outcomeTone = o => (/STOP/.test(o) ? 'loss' : /^TARGET/.test(o) ? 'gain' : '');
const INDEX = new Set(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']);
const istIso = t => { const m = String(t || '').match(/^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})(?::(\d{2}))?/); return m ? `${m[1]}T${m[2]}:${m[3] || '00'}+05:30` : null; };
/** T-1055 / T-1062: where an alert's moment opens. An index option: Insight Price vs OI on that day and strike with the
 * alert minute pinned. Anything else: the Charts page scrolled to the moment; the idea's levels are drawn only when they
 * are prices of that chart (a stock idea), never an option's premium on the underlying's chart. */
export function chartLink(idea, at, what) {
  const t = Date.parse(at || '');
  const option = Boolean(idea?.contract || idea?.strike);
  if (option && INDEX.has(idea?.symbol) && idea?.strike != null && Number.isFinite(t)) {
    const ist = new Date(t + 19800000).toISOString();
    const q = new URLSearchParams({ view: 'pvo', index: idea.symbol, date: ist.slice(0, 10), strike: `${Number(idea.strike)}${idea.option_type || ''}`, at: ist.slice(11, 16) });
    return `/market-insight?${q.toString()}`;
  }
  const q = new URLSearchParams({ symbol: idea?.symbol || '', kind: INDEX.has(idea?.symbol) ? 'index' : 'stock', at: at || '', replay: what || 'alert' });
  if (!option) for (const [k, v] of [['entry', idea?.entry], ['stop', idea?.stop], ['t1', idea?.targets?.[0]], ['t2', idea?.targets?.[1]]]) if (v != null) q.set(k, String(v));
  return `/chart?${q.toString()}`;
}

export default function ReplayDayCheck() {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [day, setDay] = useState('');
  const [starting, setStarting] = useState(false);
  const timer = useRef(null);
  const live = useRef(true);

  const load = useCallback(async () => {
    clearTimeout(timer.current);
    try {
      const next = await getReplayCheck();
      if (!live.current) return;
      setState(next);
      setError('');
      setDay(current => current || next?.last?.sessions?.[0] || next?.days?.[0] || '');
      if (next?.running) timer.current = setTimeout(load, 3000);
    } catch (e) { if (live.current) setError(e.message || 'Replay check unavailable'); }
  }, []);

  useEffect(() => {
    live.current = true;
    load();
    return () => { live.current = false; clearTimeout(timer.current); };
  }, [load]);

  async function run() {
    setStarting(true);
    setError('');
    try { await startReplayCheck(day); await load(); }
    catch (e) { setError(e.message || 'The replay did not start'); }
    finally { setStarting(false); }
  }

  const running = state?.running;
  const last = state?.last;
  const days = Array.isArray(state?.days) ? state.days : [];
  const perDay = state?.seconds_per_day || 211;
  const progress = running ? Math.min(95, Math.round(100 * (running.elapsed_s || 0) / (running.expected_s || perDay))) : 0;
  const rows = Array.isArray(last?.rows) ? last.rows : [];
  const ideas = Array.isArray(last?.idea_list) ? last.idea_list : [];
  const ideaFor = sym => ideas.find(i => i.symbol === sym) || { symbol: sym };
  const oc = last?.outcomes;

  return <section className={styles.card} aria-label="Replay a day" data-testid="replay-day">
    <header className={styles.head}>
      <h2>Replay a day</h2>
      <span className={styles.replay} title={state?.label || 'TEST / HISTORICAL REPLAY'}>REPLAY</span>
    </header>
    <p className={styles.note}>Runs a recorded day through the idea engine and the alert service, with the clock set to each
      event&apos;s own time, and checks every alert against the written rules. It runs as fast as the PC allows, about
      {' '}{Math.round(perDay / 60 * 2) / 2} minutes per day, not in real time. Temporary databases only; nothing live is touched.</p>
    <div className={styles.controls}>
      <label>Day
        <select value={day} onChange={e => setDay(e.target.value)} disabled={!days.length || Boolean(running)} aria-label="Recorded day">
          {days.map(d => <option key={d} value={d}>{dayName(d)}</option>)}
        </select>
      </label>
      <button type="button" className={styles.run} onClick={run} disabled={!day || Boolean(running) || starting || state?.freeze}>
        {running ? 'Replaying…' : starting ? 'Starting…' : 'Replay this day'}</button>
    </div>
    {state?.freeze ? <p role="status" className={styles.note}>Replays run outside market hours (08:15–15:45 IST on trading days): they share the machine with the live system.</p> : null}
    {state && !days.length ? <p role="status" className={styles.note}>No recorded days are available to replay.</p> : null}
    {error ? <p role="alert" className={styles.problem}>{error}</p> : null}
    {state?.error ? <p role="alert" className={styles.problem}>The replay of {dayName(state.error.session)} failed: {state.error.message}</p> : null}
    {running ? <div role="status" aria-live="polite" className={styles.progress} data-testid="replay-running">
      <span>Replaying {dayName(running.session)} · {duration(running.elapsed_s || 0)} of about {duration(running.expected_s || perDay)}</span>
      <span className={styles.bar}><span style={{ width: `${progress}%` }} /></span>
    </div> : null}
    {!state && !error ? <p role="status" className={styles.note}>Loading…</p> : null}
    {last ? <div data-testid="replay-result" data-result={last.result}>
      <p className={styles.summary}>
        <strong>{(last.sessions || []).map(dayName).join(', ')}</strong>
        <span className={styles.verdict} data-verdict={last.result === 'PASS' ? 'CERTIFIED' : 'REJECTED'}>
          {last.result === 'PASS' ? 'Every alert matches the rules' : `${last.failing} problem${last.failing === 1 ? '' : 's'} found`}</span>
      </p>
      <p className={styles.note}>{last.ideas ?? 'unknown'} ideas · the alert service raised {last.raised} alert{last.raised === 1 ? '' : 's'}, the rules expected {last.expected}
        {' '}· end-of-day states {last.state_checks?.ok ?? 0}/{last.state_checks?.total ?? 0} right
        {last.elapsed_s != null ? ` · took ${duration(last.elapsed_s)}` : ''}</p>
      {rows.length ? <div className={styles.tableWrap}><table className={styles.table}>
        <thead><tr><th scope="col">Time</th><th scope="col">Stock</th><th scope="col">Event</th><th scope="col">Rules expect</th><th scope="col">Alert service</th><th scope="col">Result</th><th scope="col"><span className={styles.srOnly}>Chart</span></th></tr></thead>
        <tbody>{rows.map((r, i) => <tr key={`${r.time}-${r.symbol}-${i}`} data-verdict={r.verdict}>
          <td>{clock(r.time)}</td><th scope="row">{r.symbol}</th><td>{String(r.event || '').toLowerCase().replace(/_/g, ' ')}</td>
          <td title={r.rule || undefined}>{decision(r.expected, r.expected_tier)}</td><td>{decision(r.raised, r.raised_tier)}</td>
          <td className={BAD.has(r.verdict) ? styles.loss : ''} title={(r.differences || []).join('; ') || undefined}>{VERDICT[r.verdict] || r.verdict}</td>
          <td><a className={styles.jump} href={chartLink(ideaFor(r.symbol), istIso(r.time), r.event)} aria-label={`Open the chart of ${r.symbol} at ${clock(r.time)}`}>Chart at {clock(r.time)} ↗</a></td>
        </tr>)}</tbody>
      </table></div> : <p className={styles.note}>No alerts were raised or expected on this day.</p>}
      {last.quiet_rows ? <p className={styles.note}>{last.quiet_rows} other alert-queue row{last.quiet_rows === 1 ? '' : 's'} correctly raised no alert.</p> : null}
      {ideas.length ? <div data-testid="replay-ideas">
        <h3 className={styles.sub}>Every idea that day and how it ended</h3>
        {oc ? <p className={styles.note}>{oc.target} reached a target · {oc.stopped} hit the stop · {oc.open_at_end} still open when the day ended{oc.other ? ` · ${oc.other} other` : ''}</p> : null}
        <div className={styles.tableWrap}><table className={styles.table}>
          <thead><tr><th scope="col">Fired</th><th scope="col">Stock</th><th scope="col">Idea</th><th scope="col">Levels</th><th scope="col">How it ended</th><th scope="col">Alerted</th><th scope="col"><span className={styles.srOnly}>Chart</span></th></tr></thead>
          <tbody>{ideas.map(i => <tr key={i.idea_id} data-outcome={i.outcome}>
            <td>{clock(i.fired_at)}</td><th scope="row">{i.symbol}</th>
            <td>{String(i.family || '').toLowerCase().replace(/_/g, ' ')} {i.side ? `· ${i.side}` : ''}</td>
            <td>{[i.entry != null && `E ${i.entry}`, i.stop != null && `SL ${i.stop}`, i.targets?.[0] != null && `T1 ${i.targets[0]}`].filter(Boolean).join(' · ') || 'unknown'}</td>
            <td className={styles[outcomeTone(i.outcome)] || ''}>{OUTCOME[i.outcome] || i.outcome}{i.outcome_at ? ` ${clock(i.outcome_at)}` : ''}</td>
            <td>{i.alerted ? 'yes' : i.held_out ? `no (${String(i.held_out).replace(/_/g, ' ')})` : 'no'}</td>
            <td><a className={styles.jump} href={chartLink(i, i.fired_at_iso || istIso(i.fired_at), 'idea')} aria-label={`Open the chart of ${i.symbol} when the idea fired`}>Chart ↗</a></td>
          </tr>)}</tbody>
        </table></div>
      </div> : null}
    </div> : state && !running ? <p className={styles.note}>No day replayed yet. Pick a day and press Replay this day.</p> : null}
  </section>;
}
