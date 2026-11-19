import {redirect} from 'next/navigation';
import BacktestPage from '@/components/backtesting/BacktestPage';
import BacktestPaper from '@/components/paper-ledger/PaperBoard';
import DayReview from '@/components/backtesting/DayReview';
import {backtestProps, oldTabHome} from '@/components/backtesting/backtest-routes';
import BeingBuilt from '@/components/ui/BeingBuilt';
import {BEING_BUILT} from '@/components/ui/being-built-tabs';
import ChannelReportLine from '@/components/desk/ChannelReportLine';
import CompaniesTab from '@/components/research/CompaniesTab';
import JumpRiskTab from '@/components/research/JumpRiskTab';
import CoverageTab from '@/components/research/CoverageTab';

// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): Results (default), Test (?tab=test) and Paper
// (?tab=paper; T-3633: the old /paper-ledger page is this tab); the old tab addresses redirect to their new page and card
// (components/backtesting/backtest-routes.js). Only plain ids pass: ?family=<FAMILY-SIDE> opens that idea type's detail,
// ?card=<setup id> loads a named setup in Test. T-1594: ?tab=paper&view=day-review is the Day review of one session
// (?session=YYYY-MM-DD, default the last completed one), a view of Paper.
export default async function ResearchPage({searchParams}) {
  const params = (await searchParams) || {};
  const home = oldTabHome(params);
  if (home) redirect(home);
  // T-3801: Jump risk and Companies are built; UI refinement section 19: Simulations says "Being built" until its page lands
  // T-3957: the list comes from a plain module (a value exported by a 'use client' file is only a reference on the
  // server, so the look-up found nothing and Simulations drew the Results tab under its own title)
  if (params.tab === 'jump-risk') return <JumpRiskTab />;
  if (params.tab === 'companies') return <CompaniesTab />;
  if (params.tab === 'coverage') return <CoverageTab />;   // T-3721: which idea kinds alerted under which market condition
  if (params.tab !== 'insights' && BEING_BUILT[String(params.tab || '')]) return <BeingBuilt tab={params.tab} />;
  const {tab, family, card} = backtestProps(params);
  if (tab === 'paper') {
    if (params.view === 'day-review') {
      const session = /^\d{4}-\d{2}-\d{2}$/.test(String(params.session || '')) ? params.session : null;
      // T-4238: the studied channel's one line for that day (owner only; draws nothing without a report row)
      return <><ChannelReportLine day={session} /><DayReview session={session} /></>;
    }
    return <BacktestPaper />;
  }
  return <BacktestPage tab={tab} family={family} card={card} />;
}
