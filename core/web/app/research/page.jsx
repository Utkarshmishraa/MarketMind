import {redirect} from 'next/navigation';
import BacktestPage from '@/components/backtesting/BacktestPage';
import BacktestPaper from '@/components/paper-ledger/PaperBoard';
import DayReview from '@/components/backtesting/DayReview';
import {backtestProps, oldTabHome} from '@/components/backtesting/backtest-routes';
import BeingBuilt, {BEING_BUILT} from '@/components/ui/BeingBuilt';

// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): Results (default), Test (?tab=test) and Paper
// (?tab=paper; T-3633: the old /paper-ledger page is this tab); the old tab addresses redirect to their new page and card
// (components/backtesting/backtest-routes.js). Only plain ids pass: ?family=<FAMILY-SIDE> opens that idea type's detail,
// ?card=<setup id> loads a named setup in Test. T-1594: ?tab=paper&view=day-review is the Day review of one session
// (?session=YYYY-MM-DD, default the last completed one), a view of Paper.
export default async function ResearchPage({searchParams}) {
  const params = (await searchParams) || {};
  const home = oldTabHome(params);
  if (home) redirect(home);
  // UI refinement section 19: Simulations, Jump risk and Companies say "Being built" until their pages land
  if (params.tab !== 'insights' && BEING_BUILT[String(params.tab || '')]) return <BeingBuilt tab={params.tab} />;
  const {tab, family, card} = backtestProps(params);
  if (tab === 'paper') {
    if (params.view === 'day-review') {
      return <DayReview session={/^\d{4}-\d{2}-\d{2}$/.test(String(params.session || '')) ? params.session : null} />;
    }
    return <BacktestPaper />;
  }
  return <BacktestPage tab={tab} family={family} card={card} />;
}
