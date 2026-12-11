'use client';
// Owner 11 Dec 2026 (Research made simple: two tabs, key numbers and one table): Research › Strategies. The numbers, your
// setups with their switch, and only the research rules that have an edge. Research and modelled figures, labelled;
// nothing here approves, sizes or places a trade.
import {useQueryClient} from '@tanstack/react-query';
import {PageLayout} from '@/components/ui';
import {VIEW_KEY, useBacktestView} from './use-backtest-view';
import {ruleFamiliesCard, summaryKpis} from './ResearchFamilies';
import {RunHeader} from './RunHeader';
import {myStrategiesCard} from './MyStrategyCards';
import {useCardAnchor} from '@/components/ui/card-anchor';
import own from './BacktestScreens.module.css';

export default function ResultsTab() {
  const run = useBacktestView('run');
  const mine = useBacktestView('my-strategies');
  const client = useQueryClient();
  const onSwitched = () => client.invalidateQueries({queryKey: VIEW_KEY('my-strategies')});
  useCardAnchor(!mine.isPending);
  return <main className={own.screen} data-page="backtest-results" data-testid="backtest-results">
    <h1 className="ui-sr">Research · Strategies</h1>
    <PageLayout label="Research · Strategies" kpis={summaryKpis({mine, run})}
      top={<RunHeader view={run.data} error={run.error?.message} />}
      cards={[myStrategiesCard(mine, onSwitched), ruleFamiliesCard(mine)]} />
  </main>;
}
