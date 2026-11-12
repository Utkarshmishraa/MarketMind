import {redirect} from 'next/navigation';
import BacktestPage from '@/components/backtesting/BacktestPage';
import {backtestProps, oldTabHome} from '@/components/backtesting/backtest-routes';

// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): Results (default) and Test (?tab=test); the old
// tab addresses redirect to their new page and card (components/backtesting/backtest-routes.js). Only plain ids pass:
// ?family=<FAMILY-SIDE> opens that idea type's detail, ?card=<setup id> loads a named setup in Test.
export default async function BacktestingPage({searchParams}) {
  const params = (await searchParams) || {};
  const home = oldTabHome(params);
  if (home) redirect(home);
  const {tab, family, card} = backtestProps(params);
  return <BacktestPage tab={tab} family={family} card={card} />;
}
