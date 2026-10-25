import {expect, test} from '@playwright/test';

// T-1273 (live 22 Oct 06:05): every browser write went through middleware.js to /api/service-write/<backend>/<path>,
// and the route read the browser's path (still /mia-backend/...) instead of its own params, so it answered 404
// "Not found" without calling any backend (Start AI, Desk approve, alert ack). Through the real middleware the write
// must reach the named backend: in this test run the backends are down, so the honest answer is 502, never 404.
for (const path of ['/mia-backend/server/ai/model/warm', '/mia-backend/orchestrator/api/orchestrator/alerts/a1/ack',
  // T-1757: the bare /api/orchestrator/* rewrites are deleted; the Desk's refresh write goes through /mia-backend/orchestrator
  '/mia-backend/tracker/api/trades', '/mia-backend/orchestrator/api/orchestrator/refresh']) {
  test(`T-1273 a browser write to ${path} reaches its backend`, async ({page, baseURL}) => {
    const reply = await page.request.post(path, {headers: {Origin: baseURL!}, data: {}});
    expect(reply.status(), await reply.text()).not.toBe(404);
    expect(reply.status()).toBe(502);
  });
}
