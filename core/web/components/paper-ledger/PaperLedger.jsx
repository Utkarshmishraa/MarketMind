'use client';
// Research › Paper's score card (the container is ./PaperBoard): ONE row per idea type; the row opens its scores in the
// drawer. Formatting only: every figure comes from the server (./paper-board, ./model). PAPER / SIMULATED.
import {Chip, useDrawer} from '@/components/ui';
import {usePaperLedger} from '@/hooks/usePaperLedger';
import {simulationLabel} from './model';
import {familyScoreRows, judgedLabels} from './paper-board';
import own from '@/components/backtesting/BacktestScreens.module.css';

const ROWS_IN_CARD = 6;
const SCORES_FOOT = 'Mean R after costs of the scores with enough trades; a row opens every score of that idea type.';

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

/** The one paper-score card: a row for each idea type. */
export function usePaperScoreCard() {
  const scores = usePaperLedger('LIVE');
  const rows = scores.data?.status === 'OK' ? familyScoreRows(scores.data, 'LIVE') : [];
  const title = 'Paper scores by idea type';
  if (scores.error) return {id: 'scores', title, state: 'na', reason: `Scores unavailable: ${scores.error?.message || 'Request failed'}`};
  if (scores.data?.status === 'UNAVAILABLE') return {id: 'scores', title, state: 'na', reason: scores.data.reason || 'No scores are available yet.'};
  return {id: 'scores', title, w: 2, provenance: simulationLabel('LIVE'), count: rows.length || null, urgency: 'info',
    body: scores.isPending && !scores.data ? <p className="ui-state" role="status">Loading paper scores…</p>
      : rows.length ? <ScoreRows rows={rows.slice(0, ROWS_IN_CARD)} kind="LIVE" /> : <p className={own.line}>No scores yet.</p>,
    full: rows.length > ROWS_IN_CARD ? <ScoreRows rows={rows.slice(ROWS_IN_CARD)} kind="LIVE" /> : undefined,
    footer: 'Mean R after costs, judged scores', help: SCORES_FOOT};
}
