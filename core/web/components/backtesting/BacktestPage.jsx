'use client';
// T-3273 (owner 8 Nov 2026, Backtest rebuild) / T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): the
// Backtest page. Two pages here (the shell header carries the tabs, components/shell/nav.js PAGE_TABS): Results (default:
// winning now, my strategies, idea types, research rules) and Test (run a recorded day, test a setup, the named setups);
// Paper is its own page. Tonight's run is one line at the top of both, and everything else (closest to passing, the last
// certification run, how much was tried, idea type stages, tuning) is in one Details drawer (./RunHeader). Research and
// modelled figures, labelled; nothing here approves, sizes or places a trade.
import dynamic from 'next/dynamic';
import ResultsTab from './ResultsTab';

// Test is its own chunk, downloaded when opened (Test a day reuses the Desk's run model)
const TestTab = dynamic(() => import('./TestTab'), {loading: function TestLoading() { return <p role="status">Loading the test tools…</p>; }});

/** `tab`: the URL's ?tab= (null or 'test'); `family`: ?family=<FAMILY-SIDE> opens that idea type; `card`: ?card=<setup id>. */
export default function BacktestPage({tab = null, family = null, card = null}) {
  if (tab === 'test') return <TestTab card={card} />;
  return <ResultsTab openKey={family} />;
}
