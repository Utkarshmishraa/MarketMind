import {BacktestPaper} from '@/components/backtesting/BacktestScreens';
import DayReview from '@/components/backtesting/DayReview';
import {routeMetadata} from '@/components/shell/nav';

export const metadata = routeMetadata('/paper-ledger');   // T-1399: Backtest · Paper

// T-1403 P6: the paper ledger is Backtest › Paper (the tab keeps this route).
// T-1594: ?view=day-review is the Day review of one session (?session=YYYY-MM-DD, default the last completed one): the
// same paper outcomes one card at a time, with your marks. A view of Paper, not a header tab: the 1366 px header is full.
export default async function PaperLedgerPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.view === 'day-review') {
    return <DayReview session={/^\d{4}-\d{2}-\d{2}$/.test(String(params.session || '')) ? params.session : null} />;
  }
  return <BacktestPaper />;
}
