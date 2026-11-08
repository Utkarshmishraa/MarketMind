import BacktestPage from '@/components/backtesting/BacktestPage';

// T-3273 (owner 8 Nov 2026, Backtest rebuild): Families (default) · My strategies · Research rules · Test a day · Test a
// setup, each one prepared read (components/backtesting/BacktestPage.jsx). Only plain ids pass from the URL:
// ?family=<FAMILY-SIDE> opens that family's detail, ?card=<setup id> opens a named setup in Test a setup.
const TABS = new Set(['my-strategies', 'research-rules', 'test-day', 'setup-test']);

export default async function BacktestingPage({searchParams}) {
  const params = (await searchParams) || {};
  const tab = TABS.has(String(params.tab || '')) ? params.tab : null;
  const family = /^[A-Z0-9_]+-[A-Z]+$/.test(String(params.family || '')) ? params.family : null;
  const card = /^[a-z0-9-]{1,60}$/.test(String(params.card || '')) ? params.card : null;
  return <BacktestPage tab={tab} family={family} card={card} />;
}
