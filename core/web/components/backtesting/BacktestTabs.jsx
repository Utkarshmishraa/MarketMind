'use client';
// T-1697 (live 29 Oct: Backtest 419 KB in its first 10 s, 297 KB on 26 Oct): the Backtest route's other tabs, each its own
// chunk downloaded only when that tab is opened. The page is a server component, and next/dynamic called there did not
// split these client components: the default Idea families tab downloaded Alert review's and Test a day's code with the
// Desk logic they reuse (desk-core: about 77 KB gzip in one shared chunk). next/dynamic in a client module does split.
import dynamic from 'next/dynamic';

const loading = what => function TabLoading() { return <p role="status">Loading {what}…</p>; };

export const BacktestAlertReview = dynamic(() => import('./BacktestAlertReview'), {loading: loading('alert review')});
export const BacktestTestDayRuns = dynamic(() => import('./BacktestTestDayRuns'), {loading: loading('test runs')});
export const BacktestSetupTest = dynamic(() => import('./SetupTest'), {loading: loading('test a setup')});
export const MyStrategiesTab = dynamic(() => import('./MyStrategiesTab'), {loading: loading('my strategies')});
