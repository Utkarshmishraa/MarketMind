import ResearchWorkspace from '@/components/ResearchWorkspace';
import {BacktestFamilies, BacktestTestDay} from '@/components/backtesting/BacktestScreens';

// T-1403 P6 (T-1394 section 6.7): Backtest tabs. Idea families is the default; Paper is /paper-ledger; Test a day and
// Run a test are views of this route (the shell header carries the tabs, components/shell/nav.js PAGE_TABS).
export default async function BacktestingPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'run') return <ResearchWorkspace />;
  if (params.tab === 'test-day') return <BacktestTestDay />;
  return <BacktestFamilies />;
}
