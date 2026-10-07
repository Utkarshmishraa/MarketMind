import MarketInsightSwitch from '@/components/market-insight/MarketInsightSwitch';

// T-387: native Market Insight page (replaces the iframe of the standalone Insight UI on /insight once the lead links it).
// T-392: ?mi=v2 (or the remembered toggle) shows the v2 layout; the T-387 page stays the default until it is accepted.
// Deep link from the desk: /market-insight?mi=v2&index=NIFTY&q=q3&strike=25200CE.
export default function MarketInsightPage({ searchParams }) {
  const pick = k => (typeof searchParams?.[k] === 'string' ? searchParams[k] : undefined);
  return <MarketInsightSwitch searchParams={{ mi: pick('mi'), index: pick('index'), q: pick('q'), strike: pick('strike') }} />;
}
