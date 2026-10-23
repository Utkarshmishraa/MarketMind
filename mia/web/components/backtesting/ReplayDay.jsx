'use client';
// T-1049 (owner 18 Oct: "I still don't see how I can verify this on UI"): replay one recorded day through the idea
// engine and the one alert service, then show every alert the service raised next to what the written rules expect.
// T-1227: container only, useReplayCheck (polled every 3 s while a day replays) -> replayView (./model) -> Card,
// StatusChip and the states. Test / historical replay only (temporary databases, recorded bars); nothing here approves,
// sizes or orders a trade.
import {useState} from 'react';
import {ErrorState, Loading, StatusChip} from '@/components/ui';
import {useReplayCheck, useStartReplay} from '@/hooks/useBacktest';
import {replayView} from './model';
import styles from './Backtest.module.css';

export default function ReplayDay() {
  const query = useReplayCheck();
  const start = useStartReplay();
  const view = query.data ? replayView(query.data) : null;
  const [picked, setPicked] = useState('');
  const day = picked || view?.firstDay || '';
  const running = view?.running;
  const last = view?.last;
  const error = start.error?.message || (query.isError ? query.error?.message || 'Replay check unavailable' : '');

  return <section className={styles.region} aria-label="Replay a day" data-testid="replay-day">
    {/* T-1403: the Run a test card is the frame; the REPLAY label stays on the body */}
    <p className={styles.summary}><StatusChip state="REPLAY" title={view?.label || 'TEST / HISTORICAL REPLAY'} /></p>
      <div className={styles.body}>
        <p className={styles.note}>Runs a recorded day through the idea engine and the alert service, with the clock set to each
          event&apos;s own time, and checks every alert against the written rules. It runs as fast as the PC allows, about
          {' '}{view?.minutesPerDay ?? 3.5} minutes per day, not in real time. Temporary databases only; nothing live is touched.</p>
        <div className={styles.controls}>
          <label>Day
            <select value={day} onChange={e => setPicked(e.target.value)} disabled={!view?.days.length || Boolean(running)} aria-label="Recorded day">
              {(view?.days || []).map(d => <option key={d.value} value={d.value}>{d.label}</option>)}
            </select>
          </label>
          <button type="button" className={styles.run} onClick={() => start.mutate(day)} disabled={!day || Boolean(running) || start.isPending || view?.freeze}>
            {running ? 'Replaying…' : start.isPending ? 'Starting…' : 'Replay this day'}</button>
        </div>
        {view?.freeze ? <p role="status" className={styles.note}>Replays run outside market hours (08:15–15:45 IST on trading days): they share the machine with the live system.</p> : null}
        {view && !view.days.length ? <p role="status" className={styles.note}>No recorded days are available to replay.</p> : null}
        {error ? <ErrorState title={start.error ? 'The replay did not start' : 'Replay check unavailable'} message={error} /> : null}
        {view?.error ? <ErrorState title={view.error} /> : null}
        {running ? <div role="status" aria-live="polite" className={styles.progress} data-testid="replay-running">
          <span>{running.text}</span>
          <span className={styles.bar}><span style={{width: `${running.progress}%`}} /></span>
        </div> : null}
        {query.isPending ? <Loading label="Loading the replay state" /> : null}
        {last ? <div data-testid="replay-result" data-result={last.result}>
          <p className={styles.summary}>
            <strong>{last.days}</strong>
            <span className={styles.verdict} data-verdict={last.pass ? 'CERTIFIED' : 'REJECTED'}>{last.verdict}</span>
          </p>
          <p className={styles.note}>{last.summary}</p>
          {last.rows.length ? <div className={styles.tableWrap}><table className={styles.table}>
            <thead><tr><th scope="col">Time</th><th scope="col">Stock</th><th scope="col">Event</th><th scope="col">Rules expect</th><th scope="col">Alert service</th><th scope="col">Result</th><th scope="col"><span className={styles.srOnly}>Chart</span></th></tr></thead>
            <tbody>{last.rows.map(r => <tr key={r.key} data-verdict={r.verdict}>
              <td>{r.time}</td><th scope="row">{r.symbol}</th><td>{r.event}</td>
              <td title={r.rule}>{r.expected}</td><td>{r.raised}</td>
              <td className={r.bad ? styles.loss : ''} title={r.differences}>{r.verdictText}</td>
              <td><a className={styles.jump} href={r.chart} aria-label={r.chartLabel}>Chart at {r.time} ↗</a></td>
            </tr>)}</tbody>
          </table></div> : <p className={styles.note}>No alerts were raised or expected on this day.</p>}
          {last.quiet ? <p className={styles.note}>{last.quiet}</p> : null}
          {last.ideas.length ? <div data-testid="replay-ideas">
            <h3 className={styles.sub}>Every idea that day and how it ended</h3>
            {last.outcomes ? <p className={styles.note}>{last.outcomes}</p> : null}
            <div className={styles.tableWrap}><table className={styles.table}>
              <thead><tr><th scope="col">Fired</th><th scope="col">Stock</th><th scope="col">Idea</th><th scope="col">Levels</th><th scope="col">How it ended</th><th scope="col">Alerted</th><th scope="col"><span className={styles.srOnly}>Chart</span></th></tr></thead>
              <tbody>{last.ideas.map(i => <tr key={i.key} data-outcome={i.outcome}>
                <td>{i.fired}</td><th scope="row">{i.symbol}</th><td>{i.idea}</td><td>{i.levels}</td>
                <td className={styles[i.endedTone] || ''}>{i.ended}</td><td>{i.alerted}</td>
                <td><a className={styles.jump} href={i.chart} aria-label={i.chartLabel}>Chart ↗</a></td>
              </tr>)}</tbody>
            </table></div>
          </div> : null}
        </div> : view && !running ? <p className={styles.note}>No day replayed yet. Pick a day and press Replay this day.</p> : null}
      </div>
  </section>;
}
