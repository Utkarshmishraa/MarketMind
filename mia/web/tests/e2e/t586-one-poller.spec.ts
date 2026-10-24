// T-586 follow-up (owner approved 24 Oct; data-architecture review steps 2, 4, 5): ONE poller per browser.
//   1. three tabs of the browser make one poll set (one leader tab fetches and broadcasts; the others read its answers);
//   2. a hidden tab makes no request while the event stream works (the old sound-owner tab kept polling the alerts view);
//   (3, T-1645: the framed Desk's delta case went with the frame; the React Desk's is t1645-react-desk-default.spec.ts)
// Old code: each tab polled every read itself (3 tabs = 3 requests per period), the hidden owner tab polled every 15 s, the
// Desk frame fetched its own reads with its own stream and never sent since=. SIMULATED bodies, mocked backends only.
import {test, expect, type Page} from './support/test';
import {mockShell} from './support/shell-fixtures';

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

});
