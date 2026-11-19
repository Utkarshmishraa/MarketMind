'use client';
// T-1403 P6 / T-2491 (owner 30 Oct 2026 night: numbers first, one family = one row, nothing twice): Research › Paper on
// the one-layout template.
//   KPI strip  ./paper-board paperKpis: paper trades scored, MarketMind's paper net after costs (4 weeks), how often
//              target 1 came first against the break-even rate, when the scores were built, replay studies.
//   bar        PAPER / SIMULATED (REPLAY / SIMULATED), no orders, the score source (Live / Replay) and the Day review link.
//   cards      T-3068 Paper trades today (./PaperToday: the session's paper trades as they run) ·
//              Lane alerts: session scorecard (./Scorecard, owner 12 Nov 2026: alerts, T1 / stopped / time / open, paper, base, stress) ·
//              owner 19 Nov 2026: What the last 25 sessions would have done with 1 to 5 lakh (./PaperCapital, Capital selector) ·
//              Paper scores by idea family (one row per family; the drawer holds its scores) · Session rows ·
//              Performance by idea type · What each check adds · Research summary (T-2642) · owner 16 Nov 2026:
//              Experimental ideas on paper and Options lane on paper (./PaperIdeas).
// The backtest family figures are Idea families' (never repeated here). Container only: hooks/usePaperLedger
// -> ./paper-board -> PageLayout. Nothing here approves, sizes or places a trade.
import {useState} from 'react';
import {PageLayout, Chip} from '@/components/ui';
import {usePaperLedger} from '@/hooks/usePaperLedger';
import {usePaperScoreCards} from './PaperLedger';
import {usePaperTodayCards} from './PaperToday';
import {usePaperScorecardCard} from './Scorecard';   // owner 12 Nov 2026: the lane's session scorecard
import {usePerformanceCards} from './Performance';   // T-2642 performance matrix + research summary
import {usePaperCapitalCard} from './PaperCapital';   // owner 19 Nov 2026: the paper ideas replayed on 1-5 lakh
import {usePaperIdeaCards} from './PaperIdeas';   // owner 16 Nov 2026: experimental ideas and the lane on paper
import {paperKpis, withoutPageLabel} from './paper-board';
import {simulationLabel} from './model';
import {useShellSession} from '@/lib/shell-session';
import {marketClosed} from '@/lib/data-freshness';
import own from '@/components/backtesting/BacktestScreens.module.css';

export default function BacktestPaper() {
  const [kind, setKind] = useState('LIVE');
  const live = usePaperLedger('LIVE');
  const replay = usePaperLedger('REPLAY');
  // UI spec RP4 / X5: the one off-market rule (lib/data-freshness.ts marketClosed): closed, the last build is the newest
  const kpis = paperKpis({live: live.isError ? null : live.data, replay: replay.isError ? null : replay.data,
    errors: {paper: live.isError, replay: replay.isError}, closed: marketClosed(useShellSession())});
  const today = usePaperTodayCards();
  const capital = usePaperCapitalCard();
  const scorecard = usePaperScorecardCard();
  const [scores, sessions] = usePaperScoreCards(kind);
  const performance = usePerformanceCards();
  const measured = usePaperIdeaCards();
  const bar = <div className={own.bar} data-testid="paper-ledger-page">
    {/* UI spec RP9 (16 Nov: all-caps "LIVE-DATA PAPER OUTCOME"): one short chip; the provenance words are its tooltip.
        WP-1: the shared ProvenanceChip (X16) */}
    <span data-testid="paper-ledger-banner" aria-label={simulationLabel(kind)} title={simulationLabel(kind)}><Chip tone="dec">{kind === 'REPLAY' ? 'Replay' : 'Paper'}</Chip></span>
    <span>No orders are placed, changed or cancelled.</span>
    <span className={own.barEnd}>
      <span className={own.seg} role="group" aria-label="Score source">
        <button className="ui-btn" type="button" aria-pressed={kind === 'LIVE'} onClick={() => setKind('LIVE')}>Live scores</button>
        <button className="ui-btn" type="button" aria-pressed={kind === 'REPLAY'} onClick={() => setKind('REPLAY')}>Replay scores</button>
      </span>
      {/* T-1594: the last session's cards one by one, with what happened and your marks (kept until the next 09:00) */}
      <a className="ui-btn" href="/research?tab=paper&view=day-review" data-testid="day-review-link" title="Each card of the last session: what happened and your marks">Day review ▸</a>
    </span>
  </div>;
  return <main className={own.screen} data-page="backtest-paper">
    <h1 className="ui-sr">Research · Paper</h1>
    <PageLayout label="Research · Paper" kpis={kpis} top={bar} cards={withoutPageLabel([...today, capital, scorecard, ...measured, scores, sessions, ...performance], simulationLabel(kind))} />
  </main>;
}
