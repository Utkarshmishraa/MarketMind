'use client';
// Owner 11 Dec 2026 (Research made simple): Research › Paper: the key numbers, the last session's paper trades, what is
// open now, and one table of scores by idea type. Container only: hooks/usePaperLedger -> ./paper-board -> PageLayout.
// Nothing here approves, sizes or places a trade.
import {PageLayout, Chip} from '@/components/ui';
import {usePaperLedger} from '@/hooks/usePaperLedger';
import {usePaperScoreCard} from './PaperLedger';
import {usePaperTodayCards} from './PaperToday';
import {paperKpis, withoutPageLabel} from './paper-board';
import {simulationLabel} from './model';
import {useShellSession} from '@/lib/shell-session';
import {marketClosed} from '@/lib/data-freshness';
import own from '@/components/backtesting/BacktestScreens.module.css';

export default function BacktestPaper() {
  const live = usePaperLedger('LIVE');
  // UI spec RP4 / X5: the one off-market rule (lib/data-freshness.ts marketClosed): closed, the last build is the newest
  const kpis = paperKpis({live: live.isError ? null : live.data, errors: {paper: live.isError},
    closed: marketClosed(useShellSession())});
  const today = usePaperTodayCards();
  const scores = usePaperScoreCard();
  const bar = <div className={own.bar} data-testid="paper-ledger-page">
    <span data-testid="paper-ledger-banner" aria-label={simulationLabel('LIVE')} title={simulationLabel('LIVE')}><Chip tone="dec">Paper</Chip></span>
    <span>No orders are placed.</span>
    <span className={own.barEnd}>
      {/* T-1594: the last session's cards one by one, with what happened and your marks (kept until the next 09:00) */}
      <a className="ui-btn" href="/research?tab=paper&view=day-review" data-testid="day-review-link" title="Each card of the last session: what happened and your marks">Day review ▸</a>
    </span>
  </div>;
  return <main className={own.screen} data-page="backtest-paper">
    <h1 className="ui-sr">Research · Paper</h1>
    <PageLayout label="Research · Paper" kpis={kpis} top={bar} cards={withoutPageLabel([...today, scores], simulationLabel('LIVE'))} />
  </main>;
}
