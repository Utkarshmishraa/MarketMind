import {BacktestFamilies} from '@/components/backtesting/BacktestScreens';
import {BacktestAlertReview, BacktestTestDayRuns, MyStrategiesTab} from '@/components/backtesting/BacktestTabs';

// T-1403 P6 (T-1394 section 6.7): Backtest tabs. Idea families is the default; Paper is /paper-ledger; Tuning, Test a day
// and My strategies are views of this route (the shell header carries the tabs, components/shell/nav.js PAGE_TABS).
// T-1697: the other tabs are their own chunks (components/backtesting/BacktestTabs.jsx), downloaded when opened.
// T-2452: the old daily engine ("Run a test") is deleted; the real backtest is the nightly one (Idea families).
export default async function BacktestingPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'alert-review') return <BacktestAlertReview />;
  if (params.tab === 'my-strategies') return <MyStrategiesTab />;
  if (params.tab === 'test-day') return <BacktestTestDayRuns />;
  return <BacktestFamilies details={params.details === '1'} />;   // T-2447: ?details=1 opens every family's card
}
