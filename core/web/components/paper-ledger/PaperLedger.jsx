'use client';
// T-1403 P6 / T-2491: Research › Paper's paper-score cards on the one layout (the container is ./PaperBoard). ONE row per
// idea family (its scored cells grouped: trades scored, how many can be judged, the judged cells' mean R after costs);
// the row opens the family's cells in the drawer (sample, hit rate with the server's 95 % range and the break-even
// mark, R after costs, rule, gate, split). Session rows: pick a session, show its paper rows. Formatting only: every
// figure comes from the server (./paper-board, ./model). PAPER / SIMULATED; replay stays apart from LIVE.
import {istDateWeekday} from '@/lib/ist-format';
import {useEffect, useState} from 'react';
import {Chip, useDrawer} from '@/components/ui';
import {istStamp} from '@/lib/ist-format';
import {usePaperLedger} from '@/hooks/usePaperLedger';
import rFormat from '@/lib/r-format.js';   // T-2155: the one R text
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {fetchLedgerSession, simulationLabel} from './model';
import {familyScoreRows, judgedLabels} from './paper-board';
import own from '@/components/backtesting/BacktestScreens.module.css';

const ROWS_IN_CARD = 6;
const SCORES_FOOT = 'Mean R after costs of the scores with enough trades; a row opens every score of that idea type.';
const dash = 'Not available';
const pretty = value => value == null || value === '' ? dash : String(value).replaceAll('_', ' ').toLowerCase();
const signTone = v => (!Number.isFinite(v) || v === 0 ? 'none' : v > 0 ? 'gain' : 'loss');

// T-1070 (owner 19 Oct: the Dashboard's blue / orange card shade): a result is shaded by its sign after costs, blue
// when positive, orange when negative, plain when there is not enough data
export const resultTone = value => (!Number.isFinite(value) || value === 0 ? undefined : value > 0 ? 'good' : 'bad');

/** A hit-rate bar: 0-100 %, the server's range as the band, the break-even rate as a tick. */
export function HitBar({interval, breakEven}) {
  if (!interval) return null;
  const be = breakEven ? Number(String(breakEven).replace('%', '')) : null;
  return <span className={own.pctTrack} role="img" aria-label={`${interval.label}${breakEven ? `; break-even ${breakEven}` : ''}`} title={interval.label}>
    <span className={own.pctBand} style={{left: `${interval.low * 100}%`, width: `${(interval.high - interval.low) * 100}%`}} />
    {be !== null && Number.isFinite(be) ? <span className={own.tick} style={{left: `${be}%`}} /> : null}
  </span>;
}

/** Every scored cell of one family (the drawer). */
function FamilyCells({row, kind}) {
  return <div data-testid="paper-family-detail">
    <p className={own.line}><Chip tone="dec">{simulationLabel(kind)}</Chip> {row.n} trades scored · {row.judgedText}{row.min !== null ? ` (minimum ${row.min} each)` : ''}</p>
    {row.cells.map(c => <section key={c.key} data-testid={c.testId} data-judged={c.judged ? 'yes' : 'no'} className={own.body}>
      <h3 className={own.sub}>{c.split} <Chip tone={c.gate === 'HOLD' ? 'act' : 'info'} title={c.gateWhy}>{c.gateText}</Chip> <span className={own.dim}>Rules {c.rule}</span></h3>
      <p className={own.line}>{c.sample} · {c.result}{c.r ? <> · after costs <span className={own.fig} data-tone={c.tone}>{c.r}</span></> : null}</p>
      <HitBar interval={c.interval} breakEven={c.breakEven} />
      {c.interval ? <p className={own.line}>{c.interval.label}{c.breakEven ? ` · break-even ${c.breakEven}` : ''}{c.noSkill ? ` · no-skill ${c.noSkill}` : ''}</p> : null}
      {c.note ? <p className={own.line}>{c.note}</p> : null}
    </section>)}
  </div>;
}

/** One row per family; the row opens its cells. */
function ScoreRows({rows, kind}) {
  const drawer = useDrawer();
  return <ul className={own.rows} data-testid="paper-ledger-cells">
    <li className={`${own.head} ${own.prow}`} aria-hidden="true"><span>Idea type</span><span>Scored</span><span>Judgeable</span><span>After costs (judged)</span></li>
    {rows.map(r => <li key={r.key}>
      <button type="button" className={`${own.row} ${own.prow}`} data-testid="paper-family-row" data-family={r.key}
        title={`${r.title}: ${r.n} trades scored, ${r.judgedText} · open its scores`}
        onClick={() => drawer.open({id: `paper:${kind}:${r.key}`, title: r.title, state: <Chip tone="dec">{simulationLabel(kind)}</Chip>, body: <FamilyCells row={r} kind={kind} />})}>
        <span className={own.name}>{r.title}</span>
        <span className={own.num} aria-label={`${r.n} trades`}>{r.n}</span>
        <span className={own.num}>{r.judgedText}</span>
        <span className={own.chips}>{/* UI spec RP5: one unit in this column (R after costs); the hit rate, when shown, carries its own word */}
          {r.judged.length ? judgedLabels(r.judged.slice(0, 3)).map(({cell: c, label}) => <span key={c.key} className={own.dim} data-testid="paper-family-judged">{label} <span className={own.fig} data-tone={c.tone}>{c.r || 'R not known'}</span>{c.hit ? ` · ${c.hit} hit target 1` : ''}</span>)
          : <span className={own.dim}>too few to judge</span>}</span>
      </button>
    </li>)}
  </ul>;
}

export function SessionRows({items = [], kind}) {
  if (!items.length) return <p className={own.line}>No paper rows for this session.</p>;
  return <ul className={own.rows} data-testid="paper-session-rows">{items.map((item, index) => <li key={`${item.idea_id || item.rule_version_id || item.session}-${index}`}
    className={`${own.row} ${own.srow}`} data-result={resultTone(item.net_r)}>
    <span className={own.name}>{item.tradingsymbol || item.symbol || 'Instrument not recorded'}</span>
    <span className={own.fig} data-tone={signTone(item.net_r)}>{Number.isFinite(item.net_r) ? rFormat.rText(item.net_r) : '—'}</span>
    <span className={own.dim}>{pretty(item.outcome)} · {item.family || 'idea type not recorded'} · {provenanceLabel(item.provenance || kind, 'paper')}{item.entry_at ? ` · ${istStamp(item.entry_at) || 'time unavailable'}` : ''}</span>
    {item.revision_note ? <span className={own.dim} data-testid="paper-row-revised">{item.revision_note}</span> : null}
  </li>)}</ul>;
}

/**
 * The paper-score cards for this kind (LIVE / REPLAY): `scores` (one row per family, w 2) and `sessions` (the session
 * picker and its rows). Grid cards for the page's PageLayout.
 */
export function usePaperScoreCards(kind) {
  const [selectedSession, setSelectedSession] = useState('');
  const [sessionResult, setSessionResult] = useState(null);
  const [sessionError, setSessionError] = useState('');
  const [sessionLoading, setSessionLoading] = useState(false);
  const scores = usePaperLedger(kind);
  const sessions = Array.isArray(scores.data?.sessions) ? scores.data.sessions : [];

  useEffect(() => {
    if (!sessions.includes(selectedSession)) setSelectedSession(sessions[sessions.length - 1] || '');
  }, [sessions, selectedSession]);
  useEffect(() => { setSessionResult(null); setSessionError(''); }, [kind]);

  async function showSession() {
    if (!selectedSession) return;
    setSessionLoading(true); setSessionError(''); setSessionResult(null);
    try { setSessionResult(await fetchLedgerSession(fetch, selectedSession, kind)); }
    catch (error) { setSessionError(error?.message || 'Session rows could not be loaded'); }
    finally { setSessionLoading(false); }
  }

  const rows = scores.data?.status === 'OK' ? familyScoreRows(scores.data, kind) : [];
  const label = simulationLabel(kind);   // T-2642 Part 8: each card's one provenance line
  const scoreCard = scores.error ? {id: 'scores', title: 'Paper scores by idea type', state: 'na', reason: `Scores unavailable: ${scores.error?.message || 'Request failed'}`}
    : scores.data?.status === 'UNAVAILABLE' ? {id: 'scores', title: 'Paper scores by idea type', state: 'na', reason: scores.data.reason || 'No scores are available yet.'}
      : {id: 'scores', title: kind === 'REPLAY' ? 'Replay scores by idea type' : 'Paper scores by idea type', w: 2, provenance: label, count: rows.length || null, urgency: 'info',
        body: scores.isPending && !scores.data ? <p className="ui-state" role="status">Loading {kind === 'REPLAY' ? 'replay' : 'paper'} scores…</p>
          : rows.length ? <ScoreRows rows={rows.slice(0, ROWS_IN_CARD)} kind={kind} /> : <p className={own.line}>No scored cells are available for this source.</p>,
        full: rows.length > ROWS_IN_CARD ? <ScoreRows rows={rows.slice(ROWS_IN_CARD)} kind={kind} /> : undefined,
        // owner 12 Nov 2026: no card popup (it only repeated the rows and "more"); its sentence is the card's help line,
        // and each row's popup holds that type's scores
        footer: 'Mean R after costs, judged scores', help: SCORES_FOOT};
  const sessionCard = {id: 'sessions', title: 'Session rows', provenance: label, urgency: 'info', body: <section aria-labelledby="paper-ledger-session-heading" data-testid="paper-ledger-session">
    <h3 id="paper-ledger-session-heading" className="ui-sr">Session rows</h3>
    <div className={own.form}>
      <label>Session date
        <select value={selectedSession} onChange={event => { setSelectedSession(event.target.value); setSessionResult(null); setSessionError(''); }}>
          {/* UI spec RP6 (16 Nov: a list of 39 ISO dates): each session as a day ("Fri 13 Nov") */}
          {sessions.length ? sessions.map(date => <option key={date} value={date}>{istDateWeekday(`${date}T12:00:00+05:30`) || date}</option>) : <option value="">No sessions available</option>}
        </select>
      </label>
      <button className="ui-btn" type="button" onClick={showSession} disabled={!selectedSession || sessionLoading}>{sessionLoading ? 'Loading session…' : 'Show session'}</button>
    </div>
    {sessionError ? <p className={own.said} data-ok="no" role="alert">Session rows unavailable: {sessionError}</p> : null}
    {sessionResult?.status === 'UNAVAILABLE' ? <p className={own.said} role="status">{sessionResult.reason || 'No rows are available for this session.'}</p> : null}
    {sessionResult?.status === 'OK' ? <SessionRows items={sessionResult.items} kind={kind} /> : null}
  </section>};
  return [scoreCard, sessionCard];
}
