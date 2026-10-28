import {test, expect, type Page} from './support/test';
import {ALERTS_VIEW} from './support/shell-fixtures';
import {mockTrades, OPEN_A, OPEN_B, POSITIONS} from './support/trades-fixtures';
import {pageOrder} from '../../lib/urgency.js';

// T-1474 slice 1 (owner 23 Oct: what needs action first, one urgency scale): Trades › Today orders its sections by the
// market phase from mia/config/ui/order.json (read here too, never a literal list), a section with an act row (stop
// reached) moves first whatever the phase, and rows say data-urgency on the one scale. The phone alert bar is quiet
// (info) at 0 alerts, act only with a critical one (old: critBg on every page at 0 alerts). SIMULATED, fixed clocks.
const SESSIONS: Record<string, Record<string, unknown>> = {
  preopen: {mode: 'PRE_OPEN', session: 'PRE_OPEN', trading_day: true, label: 'Pre-open'},
  session: {mode: 'LIVE', session: 'ACTIVE', trading_day: true, closes_in_seconds: 11940, label: 'In session'},
  closed: {mode: 'CLOSED', session: 'CLOSED', trading_day: true, label: 'Market closed'},
};
const CLOCK: Record<string, string> = {preopen: '09:00', session: '11:00', closed: '20:40'};
const SECTION_TESTID: Record<string, string> = {open: 'lane-open', carried: 'lane-carried', closedToday: 'lane-closed-today'};

async function openToday(page: Page, phase: string, o: {positions?: unknown; alerts?: unknown} = {}) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(`2026-10-23T${CLOCK[phase]}:00+05:30`));
  await mockTrades(page, {session: SESSIONS[phase], ...o});
  await page.goto('/personal-trades');
  const sections = page.getByTestId('pt-today-sections');
  await expect(sections).toHaveAttribute('data-phase', phase, {timeout: 30_000});
  return sections;
}
const firstSection = (sections: import('@playwright/test').Locator) => sections.locator(':scope > [role="group"]').first();

for (const phase of ['preopen', 'session', 'closed']) {
  test(`T-1474 ${CLOCK[phase]} (${phase}): the first Today section is order.json's first entry when nothing needs action`, async ({page}) => {
    const sections = await openToday(page, phase, {alerts: {...ALERTS_VIEW, alerts: []}});
    await expect(firstSection(sections)).toHaveAttribute('data-testid', SECTION_TESTID[pageOrder('trades', phase)[0]]);
    await expect(page.getByTestId('trade-row').and(page.locator('[data-urgency="act"]'))).toHaveCount(0);
    await expect(page.getByTestId('alerts-button')).toHaveAttribute('data-tone', 'info');   // quiet: 0 alerts is never red (T-2116: the header icon)
  });
}

for (const phase of ['preopen', 'session', 'closed']) {
test(`T-1474 ${CLOCK[phase]}: an open trade at its stop gives exactly one act row, first, and its section moves ahead of Closed today`, async ({page}) => {
  const atStop = {...OPEN_A, ltp: 4.0, pnl: -3900, unrealised: -3900, gross_since_entry: -3900};   // stop 4.05: reached
  const sections = await openToday(page, phase, {positions: {...POSITIONS, items: [atStop, OPEN_B, ...POSITIONS.items.slice(2)]}});
  expect(pageOrder('trades', phase)[0]).toBe(phase === 'closed' ? 'closedToday' : 'open');
  await expect(firstSection(sections)).toHaveAttribute('data-testid', 'lane-open');
  const act = page.getByTestId('trade-row').and(page.locator('[data-urgency="act"]'));
  await expect(act).toHaveCount(1);
  await expect(act).toContainText('KALYANKJIL OCT 530 PE (SIMULATED)');
  const openRows = page.getByTestId('lane-open').getByTestId('trade-row');
  await expect(openRows.first()).toHaveAttribute('data-urgency', 'act');
  await expect(openRows.nth(1)).toHaveAttribute('data-urgency', 'watch');                       // NO STOP: watch, after act
  await expect(page.getByTestId('alerts-button')).toHaveAttribute('data-tone', 'crit');        // the fixture's stop alert is critical (T-2116: the header icon)
});
}
