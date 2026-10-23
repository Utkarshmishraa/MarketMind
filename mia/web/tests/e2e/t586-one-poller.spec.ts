// T-586 follow-up (owner approved 24 Oct; data-architecture review steps 2, 4, 5): ONE poller per browser.
//   1. three tabs of the browser make one poll set (one leader tab fetches and broadcasts; the others read its answers);
//   2. a hidden tab makes no request while the event stream works (the old sound-owner tab kept polling the alerts view);
//   3. the framed Desk reads through the shell's hub (no request of its own), the shell's one event stream reaches it, and
//      a change event's re-read is a delta (since=<cursor>) whose merge equals the full list.
// Old code: each tab polled every read itself (3 tabs = 3 requests per period), the hidden owner tab polled every 15 s, the
// Desk frame fetched its own reads with its own stream and never sent since=. SIMULATED bodies, mocked backends only.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {mockShell} from './support/shell-fixtures';

const DESK_POLL = readFileSync(path.resolve(__dirname, '../../../orchestrator/dashboard/desk-poll.js'), 'utf8');
const SHARED = ['/api/orchestrator/session/mode', '/broker/kite/status', '/api/shell/stream', '/api/data-sources', '/api/operations/board'];
const pathOf = (url: string) => new URL(url).pathname.replace(/^\/mia-backend\/(orchestrator|server|tracker)/, '');

async function fixtures(page: Page) {
  await page.addInitScript(() => {
    const w = window as any;
    w.__es = [];
    class FixtureEventSource extends EventTarget {
      url: string; readyState = 0; onopen: any = null; onerror: any = null; onmessage: any = null;
      constructor(url: string) { super(); this.url = String(url); w.__es.push(this);
        setTimeout(() => { if (this.readyState === 2) return; this.readyState = 1; this.onopen?.(new Event('open')); }, 20); }
      close() { this.readyState = 2; }
    }
    Object.defineProperty(window, 'EventSource', {configurable: true, writable: true, value: FixtureEventSource});
    w.__fire = (type: string, data: string) => { for (const es of w.__es) if (es.readyState === 1) es.dispatchEvent(new MessageEvent(type, {data, lastEventId: 'fx-1'})); };
    w.__setHidden = (hidden: boolean) => {
      Object.defineProperty(document, 'hidden', {configurable: true, get: () => hidden});
      Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => (hidden ? 'hidden' : 'visible')});
      document.dispatchEvent(new Event('visibilitychange'));
    };
  });
}

test.describe('T-586 one poller per browser', () => {
  test.describe.configure({timeout: 90_000});

  test('three tabs make one poll set', async ({context}) => {
    const seen: string[] = [];
    const open = async () => {
      const page = await context.newPage();
      await fixtures(page);
      await mockShell(page, {onRequest: r => seen.push(pathOf(r.url()))});
      await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
      return page;
    };
    const first = await open();
    await first.waitForTimeout(4_000);
    await open(); const third = await open();
    await third.waitForTimeout(4_000);
    seen.length = 0;
    await third.waitForTimeout(16_500);   // a little over one 15 s period of the shell's reads
    const per = Object.fromEntries(SHARED.map(p => [p, seen.filter(s => s === p).length]));
    for (const p of SHARED) expect(per[p], `${p} in 16 s with 3 tabs: ${JSON.stringify(per)}`).toBeLessThanOrEqual(2);
    expect(Object.values(per).reduce((a, b) => a + b, 0), 'the browser still polls').toBeGreaterThan(0);
  });

  test('a hidden tab makes no request', async ({page}) => {
    const seen: string[] = [];
    await fixtures(page);
    await mockShell(page, {onRequest: r => seen.push(pathOf(r.url()))});
    await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
    await page.waitForTimeout(5_000);
    await page.evaluate(() => (window as any).__setHidden(true));
    seen.length = 0;
    await page.waitForTimeout(20_000);    // longer than every 15 s poll of the page and the shell
    expect(seen, 'requests while hidden').toEqual([]);
  });

  test("the framed Desk reads through the shell; a change event's delta merges to the full list", async ({page}) => {
    const IDEAS = '/api/orchestrator/ideas?mode=live&limit=400&notified_only=true';
    const row = (id: string, status: string) => ({idea_id: id, status, symbol: `SIM-${id}`, note: 'SIMULATED'});
    const before = {mode: 'LIVE', items: [row('a', 'ACTIVE'), row('b', 'ACTIVE'), row('c', 'WATCH')]};
    const after = {mode: 'LIVE', items: [row('n', 'ACTIVE'), row('a', 'ACTIVE'), row('c', 'T1_HIT')]};
    const delta = {mode: 'LIVE', delta: {base: 'ideas-c1', cursor: 'ideas-c2', id: 'idea_id', changed: [row('n', 'ACTIVE'), row('c', 'T1_HIT')],
      removed: ['b'], order: ['n', 'a', 'c']}};
    let changed = false;
    const ideaReads: Array<{url: string; fromFrame: boolean}> = [];
    await fixtures(page);
    await mockShell(page, {});
    await page.route('**/api/orchestrator/ideas?*', route => {
      const req = route.request(), since = new URL(req.url()).searchParams.get('since');
      ideaReads.push({url: req.url(), fromFrame: req.frame() !== page.mainFrame()});
      const answer = (body: unknown, cursor: string) => route.fulfill({status: 200, contentType: 'application/json',
        headers: {ETag: `"${cursor}"`, 'X-Delta-Cursor': cursor}, body: JSON.stringify(body)});
      if (!changed) return answer(before, 'ideas-c1');
      return since === 'ideas-c1' ? answer(delta, 'ideas-c2') : answer(after, 'ideas-c2');
    });
    await page.route('**/desk-poll.js', route => route.fulfill({status: 200, contentType: 'text/javascript', body: DESK_POLL}));
    // a stand-in Desk: the real desk-poll.js, one list read and the Desk's re-read on a change event (desk-v2.js does the same)
    await page.route('**/orchestrator-ui*', route => route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html><head><meta charset="utf-8"></head><body>
      <main id="desk-fixture">Desk fixture (SIMULATED)</main><script src="/desk-poll.js"></script><script>
      const P = window.MIA_DESK_POLL, URL_IDEAS = '${IDEAS}';
      P.subscribe(URL_IDEAS, 60000, d => { window.__ideas = d; });
      P.events.on('change', e => { for (const u of P.changedUrls(e.data)) P.refreshNow(u); });
      </script></body></html>`}));
    await page.goto('/orchestrator', {waitUntil: 'domcontentloaded'});
    const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
    await expect(frame.locator('#desk-fixture')).toBeAttached({timeout: 20_000});
    const desk = page.frames().find(f => f.url().includes('/orchestrator-ui'))!;
    await expect.poll(() => desk.evaluate(() => (window as any).__ideas?.items?.length || 0), {timeout: 20_000}).toBe(3);
    // the shell's one stream is open (the leader opens it once it has listened for older tabs) and relayed to the frame
    await expect.poll(() => page.evaluate(() => (window as any).__MM_HUB_STATS__().streamOpen), {timeout: 10_000}).toBe(true);
    await expect.poll(() => desk.evaluate(() => (window as any).MIA_DESK_POLL.events.state()), {timeout: 10_000}).toBe('open');
    changed = true;
    await page.evaluate(() => (window as any).__fire('change', JSON.stringify({type: 'new_idea', ids: ['n'], seq: 2, epoch: 'fx', schema: 1})));
    await expect.poll(() => desk.evaluate(() => (window as any).__ideas?.items?.map((r: any) => r.idea_id).join(',')), {timeout: 15_000}).toBe('n,a,c');
    expect(await desk.evaluate(() => (window as any).__ideas)).toEqual(after);           // delta merge == full reload
    expect(ideaReads.some(r => r.url.includes('since=ideas-c1')), JSON.stringify(ideaReads)).toBe(true);
    expect(ideaReads.filter(r => r.fromFrame), 'the Desk frame fetches nothing itself').toEqual([]);
    expect(await desk.evaluate(() => (window as any).__es.length), 'no event stream of the frame').toBe(0);
  });
});
