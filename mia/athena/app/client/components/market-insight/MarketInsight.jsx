'use client';
import { useCallback, useEffect, useState } from 'react';
import PageHeader from '@/components/ui/PageHeader';
import s from './MarketInsight.module.css';
import InsightHeader from './InsightHeader';
import TickerBar from './TickerBar';
import AtmSignalsTable from './AtmSignalsTable';
import OptionConfluenceTab from './OptionConfluenceTab';
import IndexChartTab from './IndexChartTab';
import OptionChartTab from './OptionChartTab';
import SignalRadarTab from './SignalRadarTab';
import TradeTrackerTab from './TradeTrackerTab';
import OiAnalyticsTab from './OiAnalyticsTab';
import StrikeLabTab from './StrikeLabTab';
import PriceVsOiTab from './PriceVsOiTab';
import SmartOiTab from './SmartOiTab';
import OptionChainTab from './OptionChainTab';
import SmartMoneyTab from './SmartMoneyTab';
import { insightApi } from './lib/api';
import { usePoll } from './usePoll';
import { DECISION_SUPPORT, PAIRS, PROVIDER_NOTE, pairOf } from './lib/labels';

// T-387: native Market Insight page. Same tabs, in the same order, as the original Insight UI (index.html of
// mia/insight-reference), reading MIA's existing Insight data service through this app's read-only relay.
export const TABS = [
  ['atm-signals', 'Live ATM ± 2 signals & matrix'],
  ['option-confluence', 'Option confluence (ATM ± 2)'],
  ['index-chart', 'Index chart'],
  ['option-chart', 'Option chart'],
  ['signals', 'Signal radar & trade guide'],
  ['trade-tracker', 'Smart trade bot'],
  ['oi-analytics', 'Call vs put OI analytics'],
  ['strike-lab', 'Strike buildup lab'],
  ['price-vs-oi', 'Price vs OI matrix'],
  ['smart-oi', 'Smart OI trends'],
  ['chain', 'Option chain matrix'],
  ['smart-money', 'Smart money & walls'],
];

const NEEDS = {
  oi: ['oi-analytics', 'signals', 'smart-money'],
  signals: ['signals'],
  smartMoney: ['smart-money'],
  chain: ['chain'],
  atm: ['atm-signals', 'signals', 'option-chart', 'trade-tracker', 'chain'],
};

function usePair(symbols, kind, tab, fetcher, ms) {
  const on = NEEDS[kind].includes(tab);
  const a = usePoll(() => (on ? fetcher(symbols[0]) : Promise.resolve(null)), `${kind}|${symbols[0]}|${on}`, on ? ms : 0);
  const b = usePoll(() => (on ? fetcher(symbols[1]) : Promise.resolve(null)), `${kind}|${symbols[1]}|${on}`, on ? ms : 0);
  return [a, b];
}

export default function MarketInsight() {
  const [pair, setPair] = useState('NIFTY_BANKNIFTY');
  const [tab, setTab] = useState('atm-signals');
  const [chartRequest, setChartRequest] = useState(null);
  const [now, setNow] = useState(() => Date.now());
  const symbols = PAIRS[pair].symbols;

  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 10000); return () => clearInterval(id); }, []);

  const session = usePoll(() => insightApi.session(), 'session', 15000);
  const indices = usePoll(() => insightApi.indices(), 'indices', 5000);
  const provider = usePoll(() => insightApi.providerStatus(), 'provider', 30000);
  const oi = usePair(symbols, 'oi', tab, sym => insightApi.oiAnalytics(sym), 5000);
  const signals = usePair(symbols, 'signals', tab, sym => insightApi.decision(sym), 5000);
  const smartMoney = usePair(symbols, 'smartMoney', tab, sym => insightApi.smartMoney(sym), 5000);
  const chains = usePair(symbols, 'chain', tab, sym => insightApi.optionChain(sym), 5000);
  const atmOn = NEEDS.atm.includes(tab);
  const atm = usePoll(() => (atmOn ? insightApi.atmSignals() : Promise.resolve(null)), `atm|${atmOn}`, atmOn ? 5000 : 0);

  const sess = session.data;
  const openChart = useCallback((symbol, strike, optionType) => {
    setChartRequest({ symbol, strike, optionType, at: Date.now() });
    setTab('option-chart');
  }, []);
  const refreshAll = () => [session, indices, provider, ...oi, ...signals, ...smartMoney, ...chains, atm].forEach(q => q.reload());
  const common = { session: sess, now };

  let body;
  if (tab === 'atm-signals') body = <AtmSignalsTable {...atm} {...common} onOpenChart={openChart} initialSymbol={symbols[0]} />;
  else if (tab === 'option-confluence') body = <OptionConfluenceTab {...common} onOpenChart={openChart} />;
  else if (tab === 'index-chart') body = <IndexChartTab {...common} />;
  else if (tab === 'option-chart') body = <OptionChartTab request={chartRequest} atm={atm} {...common} onOpenChart={openChart} />;
  else if (tab === 'signals') body = <SignalRadarTab symbols={symbols} signals={signals} oi={oi} atm={atm} {...common} onOpenChart={openChart} />;
  else if (tab === 'trade-tracker') body = <TradeTrackerTab atm={atm} {...common} onOpenChart={openChart} />;
  else if (tab === 'oi-analytics') body = <OiAnalyticsTab symbols={symbols} oi={oi} {...common} />;
  else if (tab === 'strike-lab') body = <StrikeLabTab key={pair} symbols={symbols} {...common} />;
  else if (tab === 'price-vs-oi') body = <PriceVsOiTab key={pair} initialSymbol={symbols[0]} {...common} />;
  else if (tab === 'smart-oi') body = <SmartOiTab {...common} />;
  else if (tab === 'chain') body = <OptionChainTab key={pair} symbols={symbols} chains={chains} atm={atm} {...common} />;
  else body = <SmartMoneyTab symbols={symbols} smartMoney={smartMoney} oi={oi} {...common} />;

  return (
    <main className={s.page}>
      <PageHeader title="Market insight" meta={`Option chain and OI workspace · ${PROVIDER_NOTE}`}
        purpose={`Where traders are positioned in index options: open interest (OI, contracts still open, reported in units), put/call ratios with their strike window, build-up classes and rule-based signals. ${DECISION_SUPPORT}`} />
      <InsightHeader pair={pair} onPair={setPair} session={sess} provider={provider.data} dataSource={indices.data?.source}
        onRefresh={refreshAll} refreshing={indices.loading} />
      <TickerBar indices={indices.data?.indices} vix={indices.data?.vix} breadth={indices.data?.breadth} error={indices.error}
        activeSymbols={symbols} onSelect={sym => setPair(pairOf(sym))} />
      <nav className={s.tabs} aria-label="Market analysis">
        {TABS.map(([id, label]) => (
          <button key={id} type="button" className={s.tab} aria-pressed={tab === id} onClick={() => setTab(id)}>{label}</button>
        ))}
      </nav>
      <section aria-live="polite">{body}</section>
    </main>
  );
}
