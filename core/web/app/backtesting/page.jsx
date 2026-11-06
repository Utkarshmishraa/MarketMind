import {BacktestFamilies} from '@/components/backtesting/BacktestScreens';
import {BacktestAlertReview, BacktestSetupTest, BacktestTestDayRuns, MyStrategiesTab} from '@/components/backtesting/BacktestTabs';

// T-1403 P6 (T-1394 section 6.7): Backtest tabs. Idea families is the default; Paper is /paper-ledger; Tuning, Test a day
// and My strategies are views of this route (the shell header carries the tabs, components/shell/nav.js PAGE_TABS).
// T-1697: the other tabs are their own chunks (components/backtesting/BacktestTabs.jsx), downloaded when opened.
// T-2452: the old daily engine ("Run a test") is deleted; the real backtest is the nightly one (Idea families).
export default async function BacktestingPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'alert-review') return <BacktestAlertReview />;
  if (params.tab === 'my-strategies') return <MyStrategiesTab />;
  if (params.tab === 'test-day') return <BacktestTestDayRuns />;
  // T-3125: ?card=<id> opens a named setup of My strategies; only its plain id passes
  if (params.tab === 'setup-test') return <BacktestSetupTest card={/^[a-z0-9-]{1,60}$/.test(String(params.card || '')) ? params.card : null} />;
  // T-2491: ?family=<FAMILY-SIDE> opens that family's full card (the drawer) on load
  const family = /^[A-Z_]+-[A-Z]+$/.test(String(params.family || '')) ? params.family : null;
  return <BacktestFamilies family={family} />;
}
