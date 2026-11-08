'use client';
// Backtest › My strategies (T-3144, T-3242 cards and order): one card per live setup, the live ones with an edge first, then
// the day against your trades, then every other setup (./MyStrategyCards myStrategyCardList). T-3273: one prepared read,
// GET /api/ideas/backtest/view/my-strategies (the setups, their forward record and the stored day). Owner only: a viewer
// is told it could not be read and why. Paper and research figures; nothing here approves or orders anything.
import {PageLayout} from '@/components/ui';
import {myStrategyCardList} from './MyStrategyCards';
import {useBacktestView} from './use-backtest-view';
import {RunHeader} from './RunHeader';
import own from './BacktestScreens.module.css';

export default function MyStrategiesTab() {
  const q = useBacktestView('my-strategies');
  const view = q.data;
  const cards = q.isPending ? [{id: 'mine', title: 'My strategies', body: <p className="ui-state" role="status">Loading…</p>}]
    : q.isError ? [{id: 'mine', title: 'My strategies', state: 'na', reason: `Could not be read: ${q.error.message}`}]
      : !view?.my_strategies ? [{id: 'mine', title: 'My strategies', state: 'na', reason: `Could not be read: ${view?.parts?.my_strategies?.reason || 'no reason given'}`}]
        : myStrategyCardList(view.my_strategies, view.my_day);
  return <main className={own.screen} data-page="backtest-my-strategies">
    <h1 className="ui-sr">Backtest · My strategies</h1>
    <PageLayout label="Backtest · My strategies" top={<RunHeader view={view} error={q.error?.message} />} cards={cards} />
  </main>;
}
