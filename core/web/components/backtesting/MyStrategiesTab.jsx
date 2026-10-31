'use client';
// Backtest › My strategies (T-1245): the user's own strategies and their night results, on the one-layout template.
// Moved here when the old daily engine's "Run a test" tab was deleted (T-2452). T-2507 (design 3): the rules and
// strategies register lives here too (it was a System › Kite section). RESEARCH / USER and PAPER only: nothing here
// approves a trade.
import {PageLayout} from '@/components/ui';
import MyStrategies from './MyStrategies';
import StrategyRegister from './StrategyRegister';
import own from './BacktestScreens.module.css';

export default function MyStrategiesTab() {
  const cards = [
    {id: 'mine', title: 'My strategies', chip: <span className="ui-chip" data-tone="info">RESEARCH / USER</span>, body: <MyStrategies />},
    {id: 'register', title: 'Rules and strategies', w: 2, body: <StrategyRegister />},
  ];
  return <main className={own.screen} data-page="backtest-my-strategies">
    <h1 className="ui-sr">Backtest · My strategies</h1>
    <PageLayout label="Backtest · My strategies" cards={cards} />
  </main>;
}
