'use client';
import {useEffect, useState} from 'react';
import PageHeader from '@/components/ui/PageHeader';
import {istStamp} from '@/lib/ist-format';
import {usePoll} from '@/components/market-insight/usePoll';
import {cellTestId, cellView, fetchLedger, fetchLedgerSession, simulationLabel} from './model';
import PaperIdeasCard from './PaperIdeasCard';
import s from './PaperLedger.module.css';

const dash = 'Not available';
const pretty = value => value == null || value === '' ? dash : String(value).replaceAll('_', ' ').toLowerCase();

function ScoreCard({cell, kind}) {
  const display = cellView(cell);
  const id = cellTestId(cell, kind);
  const confidence = display.interval;
  const midpoint = confidence ? Math.round((confidence.low + confidence.high) * 50) : undefined;
  return (
    <article className={s.card} data-testid={id} data-result={resultTone(display.expectancy ? cell.expectancy_r?.mean : null)}>
      <header className={s.cardHeader}>
        <h2>{cell.family || 'Unlabelled family'}</h2>
        <div className={s.chips}>
          <span className={s.chip}>Rule {cell.rule_version || 'not recorded'}</span>
          <span className={s.chip} data-kind="gate">Gate {cell.gate_verdict || 'not recorded'}</span>
          <span className={s.chip}>{pretty(cell.split)}</span>
        </div>
      </header>
      <p className={s.sample}>{display.sample}</p>
      <p className={s.result}>{display.result}</p>
      {confidence ? <>
        <div className={s.interval} role="progressbar" aria-label={confidence.label} aria-valuemin={0} aria-valuemax={100}
          aria-valuenow={midpoint} aria-valuetext={confidence.label}>
          <span className={s.range} style={{marginLeft: `${confidence.low * 100}%`, width: `${(confidence.high - confidence.low) * 100}%`}} />
        </div>
        <span className={s.intervalText}>{confidence.label}</span>
      </> : null}
      <div className={s.expectancy}>
        <span>Expectancy after costs</span>
        <strong>{display.expectancy || 'Not enough data to calculate'}</strong>
      </div>
    </article>
  );
}

// T-1070 (owner 19 Oct: the Dashboard's blue / orange card shade): a card is tinted by its result after costs, blue
// when positive, orange when negative, plain when there is not enough data
export const resultTone = value => (!Number.isFinite(value) || value === 0 ? undefined : value > 0 ? 'good' : 'bad');

function SessionCards({items = [], kind}) {
  if (!items.length) return <p className={s.state}>No paper rows for this session.</p>;
  return <div className={s.sessionGrid}>
    {items.map((item, index) => <article className={s.sessionCard} data-result={resultTone(item.net_r)} key={`${item.idea_id || item.rule_version_id || item.session}-${index}`}>
      <strong>{item.tradingsymbol || item.symbol || 'Instrument not recorded'}</strong>
      <div className={s.chips}>
        <span className={s.chip}>{item.provenance || kind}</span>
        <span className={s.chip}>{item.family || 'Family not recorded'}</span>
        <span className={s.chip}>Rule {item.rule_version || 'not recorded'}</span>
        <span className={s.chip} data-kind="gate">Gate {item.gate_verdict || 'not recorded'}</span>
      </div>
      <span className={s.sessionMeta}>{item.session || ''}{item.entry_at ? ` · entered ${istStamp(item.entry_at) || 'time unavailable'}` : ''}</span>
      <div className={s.sessionValues}>
        <span>Status: {pretty(item.status)}</span><span>Outcome: {pretty(item.outcome)}</span>
        {Number.isFinite(item.net_r) ? <span>After costs: {item.net_r.toFixed(2)} R</span> : null}
        {item.entry_fill_basis ? <span>Entry source: {pretty(item.entry_fill_basis)}</span> : null}
        {item.exit_fill_basis ? <span>Exit source: {pretty(item.exit_fill_basis)}</span> : null}
      </div>
    </article>)}
  </div>;
}

export default function PaperLedger() {
  const [kind, setKind] = useState('LIVE');
  const [selectedSession, setSelectedSession] = useState('');
  const [sessionResult, setSessionResult] = useState(null);
  const [sessionError, setSessionError] = useState('');
  const [sessionLoading, setSessionLoading] = useState(false);
  const scores = usePoll(() => fetchLedger(fetch, kind), kind, 30000);
  const sessions = Array.isArray(scores.data?.sessions) ? scores.data.sessions : [];

  useEffect(() => {
    if (!sessions.includes(selectedSession)) setSelectedSession(sessions[sessions.length - 1] || '');
  }, [sessions, selectedSession]);

  async function showSession() {
    if (!selectedSession) return;
    setSessionLoading(true);
    setSessionError('');
    setSessionResult(null);
    try {
      setSessionResult(await fetchLedgerSession(fetch, selectedSession, kind));
    } catch (error) {
      setSessionError(error?.message || 'Session rows could not be loaded');
    } finally {
      setSessionLoading(false);
    }
  }

  function chooseKind(next) {
    setKind(next);
    setSessionResult(null);
    setSessionError('');
  }

  const cells = Array.isArray(scores.data?.cells) ? scores.data.cells : [];
  const latestRun = Array.isArray(scores.data?.runs) ? scores.data.runs[scores.data.runs.length - 1] : null;
  return (
    <main className={s.root} data-testid="paper-ledger-page">
      <PageHeader title="Paper ledger" />
      <section className={s.banner} data-testid="paper-ledger-banner" aria-label={simulationLabel(kind)}>
        <strong>{simulationLabel(kind)}</strong>
        <span>Decision support only. No orders are placed, changed or cancelled.</span>
        {latestRun?.built_at ? <small>Scores built {istStamp(latestRun.built_at) || 'time unavailable'}</small> : null}
      </section>

      <div className={s.toolbar}>
        <div className={s.mode} role="group" aria-label="Score source">
          <button className={s.button} type="button" aria-pressed={kind === 'LIVE'} onClick={() => chooseKind('LIVE')}>Live scores</button>
          <button className={s.button} type="button" aria-pressed={kind === 'REPLAY'} onClick={() => chooseKind('REPLAY')}>Replay scores</button>
        </div>
        <label className={s.sessionPicker}>Session date
          <select className={s.select} value={selectedSession} onChange={event => { setSelectedSession(event.target.value); setSessionResult(null); setSessionError(''); }}>
            {sessions.length ? sessions.map(date => <option key={date} value={date}>{date}</option>) : <option value="">No sessions available</option>}
          </select>
        </label>
        <button className={s.button} type="button" onClick={showSession} disabled={!selectedSession || sessionLoading}>
          {sessionLoading ? 'Loading session…' : 'Show session'}
        </button>
      </div>

      {scores.loading && !scores.data ? <p className={s.state} role="status">Loading {kind === 'REPLAY' ? 'replay' : 'paper'} scores…</p> : null}
      {scores.error ? <p className={`${s.state} ${s.error}`} role="alert">Scores unavailable: {scores.error}</p> : null}
      {scores.data?.status === 'UNAVAILABLE' ? <p className={s.state} role="status">{scores.data.reason || 'No scores are available yet.'}</p> : null}
      {scores.data?.status === 'OK' ? <>
        <p className={s.summary}>{kind === 'REPLAY' ? 'Replay results are separate from live paper scores.' : `${scores.data.live_rows ?? 0} live paper rows · minimum sample ${scores.data.min_n ?? 'not available'}`}</p>
        {cells.length ? <div className={s.grid} data-testid="paper-ledger-cells">
          {cells.map((cell, index) => <ScoreCard key={`${cell.family}-${cell.rule_version_id || cell.rule_version}-${cell.gate_verdict}-${cell.split}-${index}`} cell={cell} kind={kind} />)}
        </div> : <p className={s.state}>No scored cells are available for this source.</p>}
      </> : null}

      <section className={s.session} aria-labelledby="paper-ledger-session-heading" data-testid="paper-ledger-session">
        <h2 id="paper-ledger-session-heading">Session rows</h2>
        <p className={s.summary}>Inspect the paper rows recorded for one session. Replay rows stay in the replay view.</p>
        {sessionError ? <p className={`${s.state} ${s.error}`} role="alert">Session rows unavailable: {sessionError}</p> : null}
        {sessionResult?.status === 'UNAVAILABLE' ? <p className={s.state} role="status">{sessionResult.reason || 'No rows are available for this session.'}</p> : null}
        {sessionResult?.status === 'OK' ? <SessionCards items={sessionResult.items} kind={kind} /> : null}
      </section>
      <PaperIdeasCard />
    </main>
  );
}
