import MarketInsightSwitch from '@/components/market-insight/MarketInsightSwitch';

// Single supported Market insight screen (T-2449: one research page per symbol, ?symbol=). An old mi= layout parameter
// is ignored; deep links still accept the selected index, question, and strike (they open the full options detail).
export default async function MarketInsightPage({ searchParams }) {
  const params = (await searchParams) || {};   // Next 15: searchParams is a Promise
  const pick = k => (typeof params[k] === 'string' ? params[k] : undefined);
  // T-1062: view=pvo&date=&at= opens Price vs OI on that day and strike with the alert minute pinned
  return <MarketInsightSwitch searchParams={{ symbol: pick('symbol'), detail: pick('detail'), index: pick('index'), q: pick('q'), strike: pick('strike'), view: pick('view'), date: pick('date'), at: pick('at') }} />;
}
