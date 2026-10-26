import {test, expect, type Page} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';
import {pageOrder} from '../../lib/urgency.js';

// T-1829 (T-1474 Desk slice; owner 23 Oct: what needs action first, one urgency scale): the Desk list's sections follow
// the market phase order of mia/config/ui/order.json `desk` (read here too, never a literal list), and every row and
// section says data-urgency on the one scale: an unacknowledged stop alert (critical) is act, nothing urgent is info.
// Fails on the old Desk: the sections were one fixed list (desk-rows.js LANES) and no row or section had data-urgency.
// SIMULATED fixture (tests/e2e/desk-fixture.cjs) on its fixed clock (11:30 IST); the phase is the session answer.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const SESSIONS: Record<string, Record<string, unknown>> = {
  preopen: {mode: 'PRE_OPEN', session: 'PRE_OPEN', label: 'Pre-open', calendar_verified: true, closes_in_seconds: 23400},
  session: {mode: 'LIVE', session: 'ACTIVE', label: 'In session', calendar_verified: true, closes_in_seconds: 11940},
  closed: {mode: 'CLOSED', session: 'CLOSED', label: 'Closed', calendar_verified: true},
};
const CLOCK: Record<string, string> = {preopen: '09:00', session: '11:00', closed: '20:40'};

async function openDesk(page: Page, phase: string, quiet: boolean) {
  const body = quiet ? {...fx.snapshot, alerts: []} : fx.snapshot;
  // the fixture's own session answer (its schedule block) with this phase's mode
  const mode = async () => ({...(await (await fetch(`${fx.base}/api/orchestrator/session/mode`)).json()), ...SESSIONS[phase]});
  await openNew(page, fx, {fixedTime: new Date(`2026-10-23T${CLOCK[phase]}:00+05:30`), override: u => (u.pathname.endsWith('/session/mode') ? mode()
    : u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? body : undefined)});
  await readyNew(page);
  const list = page.getByTestId('desk-list');
  await expect(list).toHaveAttribute('data-phase', phase, {timeout: 30_000});
  return list;
}
// T-2009: the lanes sit in the Options and Stocks (equity) sections, the same order in both
const LANES_OF = (asset: string) => `[data-testid="desk-list"] > [data-asset="${asset}"] > section[data-lane]`;
const sectionIds = async (page: Page) => {
  const [opt, stk] = await Promise.all(['option', 'stock'].map(a => page.locator(LANES_OF(a)).evaluateAll(n => n.map(s => s.getAttribute('data-lane')))));
  expect(stk).toEqual(opt);
  return opt;
};

for (const phase of ['preopen', 'session', 'closed']) {
  test(`T-1829 ${phase}: the Desk sections follow order.json and nothing urgent reads info`, async ({page}) => {
    await openDesk(page, phase, true);
    const shown = await sectionIds(page);
    expect(shown.length).toBeGreaterThan(1);
    expect(shown).toEqual(pageOrder('desk', phase).filter(id => shown.includes(id)));
    await expect(page.locator('[data-testid="desk-row"][data-urgency="act"]')).toHaveCount(0);
    await expect(page.locator('[data-testid="desk-list"] > [data-asset] > section[data-urgency="act"]')).toHaveCount(0);
  });
}

for (const phase of ['preopen', 'session', 'closed']) {
test(`T-1829 ${CLOCK[phase]}: an open trade with an unacknowledged stop alert is exactly one act row, in the first section`, async ({page}) => {
  await openDesk(page, phase, false);
  const act = page.locator('[data-testid="desk-row"][data-urgency="act"]');
  await expect(act).toHaveCount(1);
  await expect(act).toHaveAttribute('data-pos', 'p3');
  const first = page.locator(LANES_OF('option')).first();   // p3 is an option position: the Options section's first lane
  await expect(first).toHaveAttribute('data-urgency', 'act');
  await expect(first.locator('[data-urgency="act"]')).toHaveCount(1);
});
}
