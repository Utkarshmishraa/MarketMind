import MarketInsightSwitch from '@/components/market-insight/MarketInsightSwitch';

// Single supported Market insight screen. Legacy mi=v1 and mi=v2 parameters are ignored;
// deep links still accept the selected index, question, and strike.
export default function MarketInsightPage({ searchParams }) {
  const pick = k => (typeof searchParams?.[k] === 'string' ? searchParams[k] : undefined);
  return <MarketInsightSwitch searchParams={{ mi: pick('mi'), index: pick('index'), q: pick('q'), strike: pick('strike') }} />;
}
