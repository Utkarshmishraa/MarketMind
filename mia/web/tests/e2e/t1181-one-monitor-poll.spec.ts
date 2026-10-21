import {test, expect} from './support/test';
import {mockBackends} from './support/dashboard-fixtures';

// T-1181 (architecture spec 2.2/9, "one engine one role"): one /monitor poll per browser tab. The shell's global-alerts poll
// (useGlobalAlerts, every 15 s) is the only reader of GET /api/orchestrator/monitor and GET /alerts/acks; the Dashboard reads
// its answer through alerts-global/monitor-feed.js. Before T-1181 the Dashboard polled both itself (useDashboard useMonitor /
// useAcks), so a tab opened on the Dashboard read /monitor twice at once and again every 60 s.
// SIMULATED fixtures only (t552 mockBackends: a catch-all refuses anything unmocked) and a fixed, installed clock, so the
// request counts are deterministic. Run against a server built from this checkout (the gate: bash scripts/client-e2e.sh).
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const AT = new Date('2026-10-08T11:41:58+05:30');   // Thursday 8 Oct 2026, mid-session
const isMonitor = (url: string) => new URL(url).pathname.endsWith('/api/orchestrator/monitor');
const isAcks = (url: string) => new URL(url).pathname.endsWith('/api/orchestrator/alerts/acks');

test('the Dashboard tab reads /monitor and /alerts/acks through one poll only', async ({page}) => {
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
  // the page opened: exactly one read of each, by the shell's poll (live mode), not a second one by the page
  await expect.poll(() => monitor.length).toBe(1);
  expect(monitor.every((u) => new URL(u).searchParams.get('mode') === 'live')).toBe(true);
  expect(acks.length).toBeLessThanOrEqual(1);
  // the Dashboard still shows the payload it got from that one read (the fixture's CRITICAL alert is counted)
  await expect(page.getByText(/BANKNIFTY 56500 PE \(fixture\)|RELIANCE 1420 CE \(fixture\)/).first()).toBeVisible();

  // one minute later: only the shell's 15 s cadence (reads at about 1.5, 16.5, 31.5 and 46.5 s), never a second loop
  await page.clock.runFor(55_000);
  expect(monitor.length).toBeGreaterThanOrEqual(3);
  expect(monitor.length).toBeLessThanOrEqual(4);
  expect(acks.length).toBeLessThanOrEqual(monitor.length);   // at most one acknowledgement lookup per poll
});
