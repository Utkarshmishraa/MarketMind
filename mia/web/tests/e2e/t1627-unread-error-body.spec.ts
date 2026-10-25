import {expect, test} from '@playwright/test';

// Gate 79067a76 (24 Oct): the layout audit of /orchestrator never reached network idle. The framed Desk reads
// GET /coach-content.json and drops the body when the answer is not ok (`r.ok ? r.json() : null`). In this test run
// decisions is down, so the front door answers 503 + Retry-After (lib/server/backend-unavailable.cjs); that answer also
// said `Cache-Control: no-store`, and Chrome then never finishes a response whose body the page does not read, so the
// request stayed in flight for good. A "service down" answer must finish even when the page ignores its body.
// T-1710 (24 Oct): the framed Desk and /coach-content.json are deleted; T-1757 deleted the bare same-origin API paths, so
// the operations board is read through its /mia-backend/orchestrator prefix.
for (const path of ['/mia-backend/orchestrator/api/operations/board', '/mia-backend/orchestrator/api/orchestrator/monitor']) {
  test(`T-1627 the "service down" answer to ${path} finishes when the page never reads its body`, async ({page}) => {
    await page.context().clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await page.goto('/api/shell/machine');
    const finished = page.waitForEvent('requestfinished', {predicate: r => new URL(r.url()).pathname === path, timeout: 5000});
    const status = await page.evaluate(async (url) => (await fetch(url, {cache: 'no-cache'})).status, path);
    expect(status).toBe(503);
    expect((await (await finished).response())?.status()).toBe(503);
  });
}
