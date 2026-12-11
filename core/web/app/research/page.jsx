import {redirect} from 'next/navigation';
import ResultsTab from '@/components/backtesting/ResultsTab';
import BacktestPaper from '@/components/paper-ledger/PaperBoard';
import DayReview from '@/components/backtesting/DayReview';

// Owner 11 Dec 2026: Research is two tabs, Strategies (default) and Paper (?tab=paper). Any other ?tab= (a bookmark of a
// removed tab) lands on Strategies. T-1594: ?tab=paper&view=day-review is the Day review of one session
// (?session=YYYY-MM-DD, default the last completed one), a view of Paper.
export default async function ResearchPage({searchParams}) {
  const params = (await searchParams) || {};
  const tab = String(params.tab || '');
  if (tab && tab !== 'paper') redirect('/research');
  if (tab !== 'paper') return <ResultsTab />;
  if (params.view === 'day-review') {
    const session = /^\d{4}-\d{2}-\d{2}$/.test(String(params.session || '')) ? params.session : null;
    return <DayReview session={session} />;
  }
  return <BacktestPaper />;
}
