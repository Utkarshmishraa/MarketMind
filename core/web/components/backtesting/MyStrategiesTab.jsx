'use client';
// Backtest › My strategies (T-1245): the user's own strategies and their night results, on the one-layout template.
// Moved here when the old daily engine's "Run a test" tab was deleted (T-2452). T-2507 (design 3): the rules and
// strategies register lives here too (it was a System › Kite section). T-3100: each rule set is its own card, so the
// grid's columns fill the page's width. RESEARCH / USER and PAPER only: nothing here approves a trade.
// T-3125: a card per named setup (core/config/my_strategies.yaml), each with its saved result and a way to rerun it.
import {PageLayout} from '@/components/ui';
import MyStrategies from './MyStrategies';
import {useRegisterCards} from './StrategyRegister';
import {useMyStrategyCards} from './MyStrategyCards';
import {useNamedSetupCards} from './NamedSetups';
import own from './BacktestScreens.module.css';

export default function MyStrategiesTab() {
  const register = useRegisterCards();
  const live = useMyStrategyCards();   // T-3144: the setups that alert, forward results beside the research figure
  const named = useNamedSetupCards();
  const cards = [
    ...live,
    {id: 'mine', title: 'My strategies', chip: <span className="ui-chip" data-tone="info">RESEARCH / USER</span>, body: <MyStrategies />},
    ...named,
    ...register,
  ];
  return <main className={own.screen} data-page="backtest-my-strategies">
    <h1 className="ui-sr">Backtest · My strategies</h1>
    <PageLayout label="Backtest · My strategies" cards={cards} />
  </main>;
}
