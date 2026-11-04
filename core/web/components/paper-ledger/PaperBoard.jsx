'use client';
// T-1403 P6 / T-2491 (owner 30 Oct 2026 night: numbers first, one family = one row, nothing twice): Backtest › Paper on
// the one-layout template.
//   KPI strip  ./paper-board paperKpis: paper trades scored, MarketMind's paper net after costs (4 weeks), how often
//              target 1 came first against the break-even rate, when the scores were built, replay studies.
//   bar        PAPER / SIMULATED (REPLAY / SIMULATED), no orders, the score source (Live / Replay) and the Day review link.
//   cards      Paper scores by idea family (one row per family; the drawer holds its scores) · Session rows ·
//              Performance by idea type · What each check adds · Research summary (T-2642) ·
//              MarketMind vs outside calls (tiles, by weeks or month) · Add an outside call · Outside calls · Monitored ideas (T-2687: the Desk's list).
// The backtest family figures are Idea families' (never repeated here). Container only: hooks/usePaperLedger and
// hooks/useOutsideCalls -> ./paper-board -> PageLayout. Nothing here approves, sizes or places a trade.
import {useState} from 'react';
import {PageLayout, Chip} from '@/components/ui';
import {usePaperLedger} from '@/hooks/usePaperLedger';
import {useOutsideCalls} from '@/hooks/useOutsideCalls';
import {usePaperScoreCards} from './PaperLedger';
import {useOutsideCallCards} from './OutsideCalls';
import {useMonitoredCard} from '@/components/desk/Monitored';   // T-2687 the same Monitored list as the Desk
import {usePerformanceCards} from './Performance';   // T-2642 performance matrix + research summary
import {paperKpis} from './paper-board';
import {simulationLabel} from './model';
import own from '@/components/backtesting/BacktestScreens.module.css';

export default function BacktestPaper() {
  const [kind, setKind] = useState('LIVE');
  const live = usePaperLedger('LIVE');
  const replay = usePaperLedger('REPLAY');
  const outside = useOutsideCalls(4, 0);   // the same key as the outside card's default span
  const kpis = paperKpis({live: live.isError ? null : live.data, replay: replay.isError ? null : replay.data, outside: outside.isError ? null : outside.data,
    errors: {paper: live.isError, replay: replay.isError, outside: outside.isError}});
  const [scores, sessions] = usePaperScoreCards(kind);
  const outsideCards = useOutsideCallCards();
  const monitored = useMonitoredCard();
  const performance = usePerformanceCards();
  const bar = <div className={own.bar} data-testid="paper-ledger-page">
    <span data-testid="paper-ledger-banner" aria-label={simulationLabel(kind)}><Chip tone="dec">{simulationLabel(kind)}</Chip></span>
    <span>No orders are placed, changed or cancelled.</span>
    <span className={own.barEnd}>
      <span className={own.seg} role="group" aria-label="Score source">
        <button className="ui-btn" type="button" aria-pressed={kind === 'LIVE'} onClick={() => setKind('LIVE')}>Live scores</button>
        <button className="ui-btn" type="button" aria-pressed={kind === 'REPLAY'} onClick={() => setKind('REPLAY')}>Replay scores</button>
      </span>
      {/* T-1594: the last session's cards one by one, with what happened and your marks (kept until the next 09:00) */}
      <a className="ui-btn" href="/paper-ledger?view=day-review" data-testid="day-review-link" title="Each card of the last session: what happened and your marks">Day review ▸</a>
    </span>
  </div>;
  return <main className={own.screen} data-page="backtest-paper">
    <h1 className="ui-sr">Backtest · Paper</h1>
    <PageLayout label="Backtest · Paper" kpis={kpis} top={bar} cards={[scores, sessions, ...performance, ...outsideCards, monitored]} />
  </main>;
}
