'use client';
// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): Research › Test, one page in place of Test a day and
// Test a setup: both run something on recorded data and read its report. Cards: Run a recorded day, the recorded days
// and the newest run's options lane check (./BacktestTestDayRuns), then your setup, run it, its result, past runs,
// compare and the named setups (./SetupTest, ./NamedSetups). Old addresses land here with #test-day or #setup
// (./backtest-routes); ?card=<setup id> loads a named setup's settings. Research and replay figures, labelled; nothing
// here changes an alert, approves, sizes or places a trade.
import {PageLayout} from '@/components/ui';
import {useTestDayCards} from './BacktestTestDayRuns';
import {useSetupTestCards} from './SetupTest';
import {HeaderOnly} from './RunHeader';
import {useCardAnchor} from '@/components/ui/card-anchor';
import own from './BacktestScreens.module.css';

export default function TestTab({card = null}) {
  const day = useTestDayCards();
  const setup = useSetupTestCards(card);
  useCardAnchor(true);
  return <main className={own.screen} data-page="backtest-test" data-testid="backtest-test">
    <h1 className="ui-sr">Research · Test</h1>
    <PageLayout label="Research · Test" top={<HeaderOnly />} cards={testCards(day, setup)} />
  </main>;
}

const PICK_FIRST = ['test-day', 'setup', 'test-day-runs', 'setup-run', 'named'];
/** T-3636 (owner 15 Nov 2026: four narrow columns at once): two areas: pick a day or a setup and run it (one column) beside
 *  the setup editor (two columns), in that order, then the results; nothing else moves. */
export function testCards(day, setup) {
  const all = [...day, ...setup];
  const first = PICK_FIRST.map(id => all.find(c => c?.id === id)).filter(Boolean);
  return [...first, ...all.filter(c => !first.includes(c))];
}
