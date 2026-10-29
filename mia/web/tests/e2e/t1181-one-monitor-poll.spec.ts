import {test, expect} from './support/test';
import {mockBackends} from './support/dashboard-fixtures';

// T-1269: the shell's global-alerts poll reads the compact ETag-backed view=alerts endpoint; the Dashboard keeps its full
// monitor data under a separate React Query key. Both pause in hidden tabs. The shell alone reads acknowledgements.
// SIMULATED fixtures only (t552 mockBackends: a catch-all refuses anything unmocked) and a fixed, installed clock, so the
// request counts are deterministic. Run against a server built from this checkout (the gate: bash scripts/client-e2e.sh).
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const AT = new Date('2026-10-08T11:41:58+05:30');   // Thursday 8 Oct 2026, mid-session
const isMonitor = (url: string) => new URL(url).pathname.endsWith('/api/orchestrator/monitor');
const isAcks = (url: string) => new URL(url).pathname.endsWith('/api/orchestrator/alerts/acks');

test('the Dashboard separates its own monitor read from the shell alerts poll', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: AT});
  await mockBackends(page);
  const monitor: string[] = [];
  const acks: string[] = [];
  page.on('request', (request) => {
    if (isMonitor(request.url())) monitor.push(request.url());
    if (isAcks(request.url())) acks.push(request.url());
  });

  await page.goto('/dashboard');
  await page.clock.runFor(3_000);
  // one Dashboard read (view=dashboard) and one compact shell read; the same endpoint has distinct query keys/contracts
  await expect.poll(() => monitor.length).toBe(2);
  const shell = monitor.filter((u) => new URL(u).searchParams.get('view') === 'alerts');
  // T-2128: the Dashboard reads its own view=dashboard (only the fields it shows)
  const dashboard = monitor.filter((u) => new URL(u).searchParams.get('view') === 'dashboard');
  expect(shell).toHaveLength(1);
  expect(dashboard).toHaveLength(1);
  expect(monitor.every((u) => new URL(u).searchParams.get('mode') === 'live')).toBe(true);
  expect(acks.length).toBeLessThanOrEqual(1);
  // the Dashboard still shows the payload it got from that one read (the fixture's CRITICAL alert is counted)
  await expect(page.getByText(/BANKNIFTY 56500 PE \(fixture\)|RELIANCE 1420 CE \(fixture\)/).first()).toBeVisible();

  // one minute later: each endpoint follows its own 15 s query cadence; acknowledgements remain shell-only
  await page.clock.runFor(55_000);
  expect(monitor.length).toBeGreaterThanOrEqual(6);
  expect(monitor.length).toBeLessThanOrEqual(8);
  expect(acks.length).toBeLessThanOrEqual(4);   // at most one acknowledgement lookup per shell poll
});
