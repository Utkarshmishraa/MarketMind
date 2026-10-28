import {test, expect} from './support/test';
import {SHELL_NOW, indicesBody, mockShell, openAlerts} from './support/shell-fixtures';

// T-1616: nothing in the right rail moves on load or on a poll. Before: the Market panel's index numbers shifted when the
// first prices replaced the placeholders (~0.0005 CLS) and the rail foot's "About this page" moved 1241 <-> 1247 px on every
// poll, because "Checked HH:MM:SS · 2 s / 12 s" changed width and pushed it. SIMULATED backends (support/shell-fixtures),
// fixed clock; the index prices change width between polls (India VIX 9.98 -> 10.02, a move that gains a digit), as they
// do in a real session. FUNCTIONAL: the new values are shown. UX: zero layout-shift entries attributed to the rail and the
// foot's Checked line at one place and width across load + three polls (29 Oct: "About this page" left the foot for the
// header ? menu, so the foot is the Checked line alone).
const POLLS = [
  {vix: 9.98, vixPct: -0.4, nifty: 22687.65, niftyPct: -0.54},
  {vix: 10.02, vixPct: 0.4, nifty: 22701.1, niftyPct: -0.48},
  {vix: 9.9, vixPct: -1.2, nifty: 22650, niftyPct: -10.71},
  {vix: 11.45, vixPct: 12.5, nifty: 22712.35, niftyPct: 0.1},
];

test('T-1616 the rail does not move across load and three polls (index numbers, Checked time)', async ({page}) => {
  test.setTimeout(90_000);
  await page.clock.install({time: SHELL_NOW});
  await mockShell(page);
  let call = 0, elapsed = 0;   // virtual ms run so far: each answer is 7 s old at its poll, as a live feed is
  // a later route wins over mockShell's catch-all: each poll serves the next price set; the first answer is late, so the
  // panel first draws its placeholders (the first-load case)
  await page.route('**/api/market/indices', async route => {
    const p = POLLS[Math.min(call, POLLS.length - 1)];
    if (call === 0) await new Promise(r => setTimeout(r, 600));
    call += 1;
    const body = indicesBody({ageMs: 7000 - elapsed});
    body.indices[0] = {...body.indices[0], last: p.nifty, percent_change: p.niftyPct};
    body.vix = {current: p.vix, change: 0.05, percent_change: p.vixPct};
    await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  });
  await page.setViewportSize({width: 1366, height: 768});
  await page.addInitScript(() => {
    const w = window as unknown as {__railShifts: string[]};
    w.__railShifts = [];
    const name = (n: Node) => {
      const el = (n.nodeType === 1 ? n : n.parentElement) as HTMLElement | null;
      const tag = el?.closest('[data-testid],[data-index],[data-chip]');
      return `${n.nodeType === 3 ? `text "${n.textContent}"` : (n as Element).tagName} in ${tag?.getAttribute('data-testid') || tag?.getAttribute('data-index') || tag?.getAttribute('data-chip') || '?'}`;
    };
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as Array<{value: number; sources: Array<{node?: Node; previousRect: DOMRectReadOnly; currentRect: DOMRectReadOnly}>}>) {
        for (const s of e.sources || []) {
          const el = s.node && (s.node.nodeType === 1 ? s.node as Element : s.node.parentElement);
          if (el && el.closest('[data-testid="shell-rail"]')) w.__railShifts.push(`${name(s.node!)}: x ${Math.round(s.previousRect.x)} -> ${Math.round(s.currentRect.x)}, y ${Math.round(s.previousRect.y)} -> ${Math.round(s.currentRect.y)} (${e.value.toFixed(5)})`);
        }
      }
    }).observe({type: 'layout-shift', buffered: true});
  });
  await page.goto('/ui-fixture');
  await openAlerts(page);   // T-2116: the alerts rail is closed on load; the header's alert icon opens it
  const rows = page.getByTestId('market-panel');
  const vix = rows.locator('tr[data-index="India VIX"] td').first();
  const checked = page.getByTestId('alert-checked');
  const footBox = async () => { const b = (await checked.boundingBox())!; return `${Math.round(b.x)},${Math.round(b.y)},${Math.round(b.width)}`; };
  await expect(vix, 'first prices').toHaveText('9.98', {timeout: 30_000});
  await expect(checked).toHaveText(/^Checked \d\d:\d\d:\d\d · \d+ s$/);
  const xs = [await footBox()];
  for (const [i, want] of [[1, '10.02'], [2, '9.90'], [3, '11.45']] as const) {
    elapsed += 15_000;
    await page.clock.runFor(15_000);
    await expect(vix, `poll ${i}: VIX`).toHaveText(want);
    await expect(rows.locator('tr[data-index="NIFTY 50"] td').first(), `poll ${i}: NIFTY`).toHaveText(new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2}).format(POLLS[i].nifty));
    xs.push(await footBox());
  }
  // the Checked age walks through one- and two-digit seconds between polls
  for (const s of [3, 9]) { elapsed += s * 1000; await page.clock.runFor(s * 1000); xs.push(await footBox()); }
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  expect.soft(new Set(xs).size, `Checked line x,y,width across polls: ${xs.join(' | ')}`).toBe(1);
  const shifts = await page.evaluate(() => (window as unknown as {__railShifts: string[]}).__railShifts);
  expect(shifts, 'layout-shift entries attributed to the rail').toEqual([]);
});
