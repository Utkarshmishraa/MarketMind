import ResearchPage from './ResearchPage';

/** The single supported Market insight page (T-2449: one research page per symbol). Legacy /option-chain, ?index= and the
 *  option deep links (?q=, ?strike=, ?view=pvo) resolve to it; the deep links open its full options detail. */
export default function MarketInsightSwitch({ searchParams = {} }) {
  return <ResearchPage initialParams={searchParams} />;
}
