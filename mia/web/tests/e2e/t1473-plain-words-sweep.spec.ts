import {test, expect, type Page} from './support/test';
import {settle, scan, sweep as sweepWith, report} from './support/visible-text';
import * as P from '../../lib/ui-core/plain-words.js';
import {PAGES} from './support/sweep-pages';

// T-1473 (owner 23 Oct 21:00: "on UI we still have no understandable text, can we get them removed and put meaningful
// context instead"): every page and view at 1366x768 on SIMULATED data with a fixed clock, then every KPI drawer and every
// card drawer of it, must show no internal code in its visible text: no SCREAMING_CASE or snake_case word
// (NO_RECORDED_REPORTS, KITE_LIVE, time_facts, risk.yaml option_quality.min_option_oi ...), no UNCALIBRATED /
// UNVALIDATED, no "name match", "not measured" or "unversioned". The words come from lib/ui-core/plain-words.js; the raw
// code may stay in a title tooltip. Tickers, CE/PE, GTT, LTP, P&L, IST, SHADOW, OI, VIX and F&O have no underscore, so
// they pass. Fails on the old build (System › Jobs read NO_RECORDED_REPORTS, News "RELIANCE · name match", Options
// "score neutral · not measured", the shell "Version unversioned", ...). Live 24 Oct (387f5b60) the Dashboard read
// "Bias TREND_DOWN" and the System service cards "SIGNAL_ENGINE" / "BATCH_SCHEDULER": the sweep's mocks now carry those
// server values (support/sweep-pages.ts DASH_PLAN; ops-board-fixture cards without latency, as live), so any
// UPPER_SNAKE token on those pages fails here.
// T-1728: the screen list (lib/ui-core/plain-words.js SCREEN_FORBIDDEN_SOURCE: the codes, ticket / decision ids, API
// paths and raw status words such as UNVERIFIED, UNAVAILABLE, UNKNOWN) is swept on EVERY page in the shell (Market panel
// phase chip, mode, Kite, data, Alert box) and on the whole of System › Checks (old: "UNVERIFIED", "SESSION SCHEDULE
// UNAVAILABLE", a check tag "UNAVAILABLE"). T-1801: System › Overview and Settings too (old: "Watchdog: OK", "UNAVAILABLE
// (registry row ... missing)", "masked user ID UNAVAILABLE"). The page bodies of Options and the Desk still carry raw
// words in their own texts (ticketed for their owners); they move onto the screen list when those are fixed.
const SCREEN_PAGES = ['/system', '/system?view=checks', '/system?view=settings'];
const FORBIDDEN = P.FORBIDDEN_SOURCE as string;
const SCREEN = P.SCREEN_FORBIDDEN_SOURCE as string;
const sweep = (page: Page, label: string) => sweepWith(page, FORBIDDEN, label);

async function at(page: Page, when: Date | string | number) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(when));
}

for (const p of PAGES) {
  test(`T-1473 ${p.name} at 1366x768: no internal code in the visible text, page and drawers`, async ({page}) => {
    test.setTimeout(120_000);
    await at(page, p.when);
    await p.mock(page);
    await page.goto(p.path);
    await settle(page);
    expect(report(await sweep(page, p.name)), `${p.name}: internal codes on screen`).toEqual([]);
    expect(report(await scan(page, SCREEN, `${p.name} › shell`, '[data-testid="shell-rail"]')), `${p.name}: ids, paths or raw status words in the shell`).toEqual([]);
    if (SCREEN_PAGES.includes(p.path)) expect(report(await sweepWith(page, SCREEN, p.name)), `${p.name}: ids, paths or raw status words`).toEqual([]);
  });
}

test('T-1473 the shared map: a code reads in words and keeps the raw code for the tooltip', () => {
  expect(P.plain('NO_RECORDED_REPORTS')).toEqual({text: 'no report yet', title: 'NO_RECORDED_REPORTS'});
  expect(P.plainText('enforcement unknown risk.yaml option_quality.min_option_oi')).toBe('enforcement unknown risk settings: minimum option OI');
  expect(P.plainText('Pinned NIFTY')).toBe('Pinned NIFTY');
  expect(P.internalTokens('NIFTY 25200 CE · GTT · LTP · P&L · IST · SHADOW · OI · VIX · F&O')).toEqual([]);
  expect(P.internalTokens('WORKER_RUNNING · time_facts · UNCALIBRATED')).toEqual(['WORKER_RUNNING', 'time_facts', 'UNCALIBRATED']);
  // live 24 Oct: the regime code and the service names the System cards fell back to
  expect(['TREND_DOWN', 'SIGNAL_ENGINE', 'BATCH_SCHEDULER'].map(P.plainText)).toEqual(['trend down', 'live signal recorder', 'nightly job scheduler']);
  // T-1728: raw status words in words, and the one screen list catches ids, paths and status words
  expect(P.plainText('UNKNOWN: no stop set')).toBe('not known: no stop set');
  expect(P.plainText('Session schedule UNVERIFIED · checks run')).toBe('Session schedule not verified · checks run');
  expect(P.statusWord('UNAVAILABLE')).toBe('not available');
  expect(P.screenTokens('T-400 · GET /api/orchestrator/risk-day · D-006 · UNVERIFIED · time_facts'))
    .toEqual(['T-400', '/api/', 'D-006', 'UNVERIFIED', 'time_facts']);
  expect(P.screenTokens('NIFTY 25200 CE · STALE · not available · SHADOW · NO CALENDAR · PASS')).toEqual([]);
});
