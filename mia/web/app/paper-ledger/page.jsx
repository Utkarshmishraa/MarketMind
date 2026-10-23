import {BacktestPaper} from '@/components/backtesting/BacktestScreens';
import {routeMetadata} from '@/components/shell/nav';

export const metadata = routeMetadata('/paper-ledger');   // T-1399: Backtest · Paper

// T-1403 P6: the paper ledger is Backtest › Paper (the tab keeps this route).
export default function PaperLedgerPage() {
  return <BacktestPaper />;
}
