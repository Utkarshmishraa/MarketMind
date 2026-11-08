'use client';
// T-3273 (owner 8 Nov 2026, Backtest rebuild): the Backtest page. Tabs (the shell header carries them, components/shell/
// nav.js PAGE_TABS): Families (default) · My strategies · Research rules · Test a day · Test a setup. Each tab's first view
// is ONE prepared read (./use-backtest-view); tonight's run is one line at the top of every tab, and everything else
// (closest to passing, the last certification run, how much was tried, idea type stages, tuning) is in one Details
// drawer (./RunHeader). Research and modelled figures, labelled; nothing here approves, sizes or places a trade.
import dynamic from 'next/dynamic';
import FamiliesTab from './FamiliesTab';
import {HeaderOnly} from './RunHeader';

const loading = what => function TabLoading() { return <p role="status">Loading {what}…</p>; };
// each other tab is its own chunk, downloaded when opened (Test a day reuses the Desk's run model)
const MyStrategiesTab = dynamic(() => import('./MyStrategiesTab'), {loading: loading('my strategies')});
const ResearchRulesTab = dynamic(() => import('./ResearchRulesTab'), {loading: loading('research rules')});
const TestDayTab = dynamic(() => import('./BacktestTestDayRuns'), {loading: loading('test a day')});
const SetupTestTab = dynamic(() => import('./SetupTest'), {loading: loading('test a setup')});

/** `tab`: the URL's ?tab=; `family`: ?family=<FAMILY-SIDE> opens that family's detail; `card`: ?card=<setup id>. */
export default function BacktestPage({tab = null, family = null, card = null}) {
  if (tab === 'my-strategies') return <MyStrategiesTab />;
  if (tab === 'research-rules') return <ResearchRulesTab />;
  if (tab === 'test-day') return <TestDayTab top={<HeaderOnly />} />;
  if (tab === 'setup-test') return <SetupTestTab card={card} top={<HeaderOnly />} />;
  return <FamiliesTab openKey={family} />;
}
