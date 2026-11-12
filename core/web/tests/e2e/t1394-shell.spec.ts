import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, indicesBody, mockShell, openAlerts} from './support/shell-fixtures';

// T-1399 (T-1394 section 2; owner froze the layout 22 Oct ~20:50; owner 22 Oct 19:05 "keep the time in the header, and lose
// nothing from the footer"): the one shell. SIMULATED backends (support/shell-fixtures), fixed clock, layout numbers from
// core/config/ui/layout.json. FUNCTIONAL: indices, session, Kite, data age and open risk in the Market panel with ages and
// honest states; one /api/ideas/market/indices request per poll for the whole app; the Alert box lists, pins and acknowledges;
// every old footer item has a home. UX: one header line that never overflows, the clock always in the header, the
// Market strip under it and (T-2116, owner 29 Oct) the alerts rail closed on load, opened by the header's alert icon at
// the breakpoint width; nothing shifts. Fails on the old shell: footer, status pills in the header, no panel.
const PAGES = ['/dashboard', '/orchestrator', '/personal-trades', '/market-insight', '/chart', '/news', '/backtesting', '/system', '/portfolio', '/system?tab=ai', '/ui-fixture'];
const SIZES = [[LAYOUT.viewports.laptop.w, LAYOUT.viewports.laptop.h, '1366'], [LAYOUT.viewports.desktop.w, LAYOUT.viewports.desktop.h, '1920']] as const;
const shell = (page: Page) => page.locator('[data-shell="app"]');
const panel = (page: Page) => page.getByTestId('market-panel');
// owner 4 Nov 2026: the status chips are in the header, once, next to the clock (StatusChips)
const chips = (page: Page) => page.getByTestId('status-chips');

for (const [w, h, bp] of SIZES) {
  test(`T-1399 every page at ${w}x${h}: one header line with the clock, the Market strip under it, the alerts rail on the icon, no footer`, async ({page}) => {
    test.setTimeout(180_000);
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.setViewportSize({width: w, height: h});
    for (const path of PAGES) {
      await page.goto(path);
      await expect(panel(page).locator('tr[data-index="NIFTY 50"] td').first(), `${path}: NIFTY price`).toHaveText('22,687.65', {timeout: 30_000});
      await expect(page.locator('[data-chip="clock"]'), `${path}: the clock is in the header`).toHaveText('12:03');
      // T-2116: closed on load; T-1655: the box's rules arrive right after the first paint (its frame holds the place until then)
      await expect(page.getByTestId('shell-rail'), `${path}: the rail is closed on load`).toBeHidden();
      await openAlerts(page);
      await expect(page.getByTestId('alert-box'), `${path}: the Alert box is live`).toBeVisible();
      const f = await page.evaluate(() => {
        const hdr = document.querySelector('[data-testid="shell-header"]') as HTMLElement;
        const rail = document.querySelector('[data-testid="shell-rail"]') as HTMLElement;
        const clock = document.querySelector('[data-chip="clock"]')!.getBoundingClientRect();
        const end = document.querySelector('[data-testid="shell-header-end"]')!.getBoundingClientRect();
        const box = rail.getBoundingClientRect();
        const hb = hdr.getBoundingClientRect();
        return {hdrH: hb.height, hdrBottom: hb.bottom, railTop: box.top, overflow: hdr.scrollWidth > hdr.clientWidth + 1, railW: box.width, railH: box.height,
          // owner 4 Nov: a status chip is never cut, it wraps with the clock group onto the header's second row
          chipsCut: [...hdr.querySelectorAll<HTMLElement>('[data-testid="status-chips"] [data-chip]')].filter(c => {
            const r = c.getBoundingClientRect();
            return r.width === 0 || r.right > hb.right + 1 || r.bottom > hb.bottom + 1 || c.scrollWidth > c.clientWidth + 1;
          }).map(c => c.getAttribute('data-chip')),
          clockIn: clock.right <= hdr.getBoundingClientRect().right && clock.width > 0, endIn: end.right <= hdr.getBoundingClientRect().right + 1,
          // T-1561: every page tab is drawn in full inside the header (a fit that hid or clipped a tab would pass the line check)
          tabsCut: [...hdr.querySelectorAll<HTMLElement>('[data-testid="page-tabs"] .ui-tab')].filter(t => {
            const r = t.getBoundingClientRect();
            // T-3103 (six Backtest tabs on the first row, the clock group on the second, owner 4 Nov): the clock group
            // can cut a tab only on its own row; the header's right edge cuts on any
            const sameRow = r.top < end.bottom && r.bottom > end.top;
            return r.width === 0 || r.right > hb.right + 1 || (sameRow && r.right > end.left + 1) || t.scrollWidth > t.clientWidth + 1;
          }).map(t => t.textContent),
          footers: document.querySelector('[data-shell="app"]')!.querySelectorAll(':scope > footer, :scope > div > footer, [data-testid="shell-strip"]').length,
          mktH: (document.querySelector('[data-testid="market-panel"]') as HTMLElement).getBoundingClientRect().height,
          alertTop: (document.querySelector('[data-testid="alert-box"]') as HTMLElement).getBoundingClientRect().top};
      });
      // owner 4 Nov 2026 (status chips in the header, layout.json header.chipCh): the header is one top-h row, or two when
      // the chips do not fit beside the pages and tabs (they take the second row with the clock group), never cut
      expect(f.hdrH, `${path}: header is at least top-h`).toBeGreaterThanOrEqual(LAYOUT.topH - 0.5);
      expect(f.hdrH, `${path}: header is at most two rows`).toBeLessThanOrEqual(2 * LAYOUT.topH);
      expect(f.chipsCut, `${path}: every status chip is drawn in full inside the header`).toEqual([]);
      expect(f.overflow, `${path}: nothing of the header is cut sideways`).toBe(false);
      // T-2828: the open rail starts under the header, whatever its rows (it covered the alert icon of a two-row header)
      expect(Math.abs(f.railTop - f.hdrBottom), `${path}: the rail starts at the header bottom`).toBeLessThanOrEqual(1);
      expect(f.clockIn && f.endIn, `${path}: clock, Refresh and ? are visible`).toBe(true);
      expect(f.tabsCut, `${path}: every page tab is visible in full`).toEqual([]);
      expect(Math.abs(f.railW - LAYOUT.bp[bp].box), `${path}: rail width`).toBeLessThanOrEqual(1);
      expect(f.railH, `${path}: rail is full height under the header`).toBeGreaterThanOrEqual(h - f.hdrBottom - 1);
      expect(f.mktH, `${path}: Market strip is one thin row`).toBeLessThanOrEqual(LAYOUT.stripH + 1);
      expect(f.alertTop, `${path}: the Alert box is on screen`).toBeLessThan(h - 100);
      expect(f.footers, `${path}: no footer`).toBe(0);
      await page.keyboard.press('Escape');
    }
  });
}

test('T-1399 / T-2507 Market strip: session, Kite until, prices and capture, Ready, open risk (never P&L), alerts and four indices + VIX with one shared age', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/backtesting');
  const p = panel(page), c = chips(page);
  await expect(c.locator('[data-chip="phase"]')).toHaveText(/^IN SESSION · 3 h 1\d min left$/);
  await expect(c.locator('[data-chip="mode"]')).toHaveCount(0);   // T-2507: "No orders" is in the ? menu, not the strip
  await expect(c.locator('[data-chip="system"]')).toHaveCount(0);   // T-2507: the Ready chip replaced the System pill
  await expect(c.locator('[data-chip="kite"]')).toHaveText('Kite OK until 06:00');
  await expect(page.getByTestId('alerts-button')).toBeVisible();   // owner 4 Nov: the alert count is the bell, no second chip
  // T-3410 (owner 12 Nov 2026): Data, Ready and Open risk are in the Status button's details, not in the row
  await expect(c.locator('[data-chip="data"], [data-chip="ready"], [data-chip="risk"]')).toHaveCount(0);
  await c.locator('[data-control="status-why"]').click();
  const why = c.getByTestId('market-why');
  await expect(why.getByTestId('status-data')).toHaveText('Prices 7 s · capture OK');   // T-2509: the board's header.data
  await expect(why.locator('[data-chip="ready"] a')).toHaveAttribute('href', '/system');
  await expect(why.getByTestId('market-open-risk').locator('a')).toHaveText('3 open · ₹16,394 at stops ›');
  await expect(why.getByTestId('market-open-risk').locator('a')).toHaveAttribute('href', '/personal-trades?sort=risk');
  await expect(why).toContainText('Kite stream connected');
  await page.keyboard.press('Escape');
  await expect(p).not.toContainText(/P&L|42,264|realised/i);
  const rows = await p.locator('tr[data-index]').evaluateAll(trs => trs.map(tr => [...tr.children].map(c => c.textContent)));
  expect(rows).toEqual([   // T-2580: short plain names (layout.json ticker.shortNames)
    ['Nifty', '22,687.65', '▼ −0.54%'], ['Bank Nifty', '54,925.70', '▼ −0.09%'], ['Fin Nifty', '24,657.70', '▼ −0.14%'],
    ['Midcap', '13,315.20', '▼ −0.39%'], ['VIX', '15.76', '▲ +0.51%']]);
  // the full name is the row's title (first) and the name cell's accessible name
  for (const name of ['NIFTY 50', 'BANK NIFTY', 'FIN NIFTY', 'MIDCAP', 'India VIX']) {
    await expect(p.getByRole('rowheader', {name, exact: true})).toHaveCount(1);
    await expect(p.locator(`tr[data-index="${name}"]`)).toHaveAttribute('title', new RegExp(`^${name} · `));
  }
  // T-2580: ONE data age for the row; each index keeps its own age in its title
  await expect(p.getByTestId('market-age')).toHaveText('7 s');
  for (const name of ['NIFTY 50', 'BANK NIFTY', 'FIN NIFTY', 'MIDCAP', 'India VIX']) {
    await expect(p.locator(`tr[data-index="${name}"]`)).toHaveAttribute('title', /price age 7 s$/);
  }
  expect(await p.locator('text=SENSEX').count(), 'no SENSEX for now (owner)').toBe(0);
  // each part in full words, including the Kite stream and the system health that left the footer: the ? menu's Learn
  // mode keeps the Status details open
  await page.getByTestId('shell-header').locator('[data-control="menu"]').click();
  await page.getByRole('menu', {name: 'Help and display'}).locator('[data-control="learn"]').click();
  await expect(c.getByTestId('market-why')).toContainText('Kite stream connected');
  await expect(c.getByTestId('market-why-ready')).toBeVisible();
});

test('T-1399 Market panel honest states: stale prices, prices not readable, market closed, Kite logged out', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await mockShell(page, {indices: indicesBody({ageMs: 180_000})});
  await page.goto('/backtesting');
  await expect(panel(page)).toHaveAttribute('data-state', 'stale');
  await expect(panel(page).getByTestId('market-warn')).toHaveText('Prices 3 min old: stops still watched');
  await expect(panel(page).getByTestId('market-warn')).toHaveAttribute('title', 'Index prices 3 min old: stops are still checked from the trade feed');
  await expect(panel(page).locator('tr[data-index="NIFTY 50"]')).toHaveAttribute('data-age-state', 'stale');

  await page.unrouteAll({behavior: 'ignoreErrors'});
  await mockShell(page, {indices: indicesBody({missing: true})});
  await page.goto('/backtesting');
  await expect(panel(page)).toHaveAttribute('data-state', 'unreadable');
  await expect(panel(page).getByTestId('market-warn')).toHaveText('Prices not readable yet');
  await expect(panel(page).getByTestId('market-warn')).toHaveAttribute('title', 'Index prices could not be read: Kite session expired');

  await page.unrouteAll({behavior: 'ignoreErrors'});
  await mockShell(page, {session: {mode: 'CLOSED', session: 'POST_MARKET', trading_day: true, opens_in_seconds: 62000}, indices: indicesBody({ageMs: 3_600_000})});
  await page.goto('/backtesting');
  await expect(panel(page)).toHaveAttribute('data-state', 'closed');
  await expect(panel(page).getByTestId('market-age')).toHaveText('close');   // T-2580: one age for the row
  await expect(panel(page).getByTestId('market-warn')).toHaveCount(0);

  await page.unrouteAll({behavior: 'ignoreErrors'});
  await mockShell(page, {kite: {connected: false, hasCredentials: true, tokenExpired: true, tokenUnverified: false}});
  await page.goto('/backtesting');
  await expect(chips(page).locator('[data-chip="kite"]')).toHaveText('Kite logged out');
  await expect(chips(page).locator('[data-chip="kite"]')).toHaveAttribute('data-tone', 'crit');
  // T-3410: Kite once: the chip's popover holds the Log in link (no second Kite item)
  await chips(page).locator('[data-chip="kite"]').click();
  await expect(page.getByTestId('kite-warn')).toHaveAttribute('href', '/system?view=kite');
  await page.keyboard.press('Escape');
  // the strip keeps its height in every state, so the page under it never moves
  expect(Math.round((await panel(page).boundingBox())!.height)).toBe(LAYOUT.stripH);
  const cut = await chips(page).locator('[data-chip], [data-control="status-why"]').evaluateAll(els => els.filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent));
  expect(cut, 'no status chip is cut off').toEqual([]);
});

test('T-1399 one /api/ideas/market/indices request per poll for the whole app (pages read the shell copy)', async ({page}) => {
  test.setTimeout(120_000);
  const hits: number[] = [];
  await page.clock.install({time: SHELL_NOW});
  await mockShell(page, {onRequest: r => { if (new URL(r.url()).pathname.endsWith('/api/ideas/market/indices')) hits.push(Date.now()); }});
  await page.setViewportSize({width: 1366, height: 768});
  for (const path of ['/dashboard', '/system', '/backtesting']) {
    hits.length = 0;
    await page.goto(path);
    await expect(panel(page).locator('tr[data-index="NIFTY 50"] td').first()).toHaveText('22,687.65', {timeout: 30_000});
    await page.clock.runFor(2_000);
    expect(hits.length, `${path}: one read on load`).toBe(1);
    for (let poll = 1; poll <= 3; poll++) {
      await page.clock.runFor(15_000);
      await expect.poll(() => hits.length, {message: `${path}: poll ${poll}`}).toBe(1 + poll);
    }
  }
});

test('T-1399 every old footer item has its new place (owner 22 Oct 19:05: lose nothing)', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/personal-trades');
  const hdr = page.getByTestId('shell-header');
  // status pills of the old footer / top bar -> the header's status chips (owner 4 Nov 2026)
  // (T-2507: the System pill became the Ready chip; "No orders" is a fixed fact in the ? menu, checked below)
  for (const chip of ['phase', 'kite', 'data', 'ready']) await expect(chips(page).locator(`[data-chip="${chip}"]`), chip).toBeVisible();
  // clock, Refresh + refreshed time -> header right end
  await expect(hdr.locator('[data-chip="clock"]')).toHaveAttribute('title', /12:03 IST · .* · refreshed \d+ s ago/);
  await expect(hdr.locator('[data-control="refresh"]')).toHaveAttribute('title', /refreshed \d+ s ago/);
  // Help, Tour, Learn, Density, version -> the ? menu
  await hdr.locator('[data-control="menu"]').click();
  const menu = page.getByRole('menu', {name: 'Help and display'});
  for (const control of ['help', 'tour', 'learn', 'density']) await expect(menu.locator(`[data-control="${control}"]`), control).toHaveCount(1);
  await expect(menu.getByTestId('no-orders-line'), 'the old mode pill: No orders').toBeVisible();
  await expect(menu.getByTestId('marketmind-version')).toContainText('Version');
  await menu.getByRole('button', {name: 'Compact'}).click();
  await expect(page.locator('html')).toHaveAttribute('data-density', 'compact');
  await menu.locator('[data-control="learn"]').click();
  // (T-2507: "No orders" is the ? menu's fixed line, checked above; the panel's words explain its own chips)
  await expect(chips(page).getByTestId('market-why'), 'Learn mode explains the chips').toContainText('Open risk only, never P&L');
  await expect(chips(page).locator('[data-chip="ws"]'), 'the Kite stream in full words').toHaveCount(1);
  await menu.locator('[data-control="help"]').click();
  await expect(page.getByRole('dialog', {name: 'Keyboard shortcuts'})).toBeVisible();
  await page.keyboard.press('Escape');
  // Other pages links -> page tabs (Portfolio = Trades › Holdings, Paper ledger = Backtest › Paper, AI / Dev board = System)
  await expect(hdr.getByTestId('page-tabs').getByRole('link', {name: 'Holdings'})).toHaveAttribute('href', '/portfolio');
  await page.goto('/paper-ledger');
  // the page menu's own link (owner 4 Nov: the header also holds the Ready chip, "Ready: open System › Health")
  const nav = hdr.getByRole('navigation', {name: 'Pages'});
  await expect(nav.getByRole('link', {name: 'Backtest', exact: true})).toHaveAttribute('aria-current', 'page');
  await expect(hdr.getByTestId('page-tabs').getByRole('link', {name: 'Paper'})).toHaveAttribute('aria-current', 'page');
  await page.goto('/ai');
  await expect(nav.getByRole('link', {name: 'System', exact: true})).toHaveAttribute('aria-current', 'page');
  await expect(hdr.getByTestId('page-tabs').getByRole('link', {name: 'AI'})).toHaveAttribute('aria-current', 'page');
  // the 8 pages, in order
  await expect(hdr.getByRole('navigation', {name: 'Pages'}).getByRole('link')).toHaveText(['Dashboard', 'Desk', 'Trades', 'Options', 'Charts', 'News', 'Backtest', 'System']);
});

test('T-1399 / owner 4 Nov: the status chips only in the header group, no prices in the header (shell level)', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.setViewportSize({width: 1366, height: 768});
  for (const path of ['/backtesting', '/system', '/ai/news']) {
    await page.goto(path);
    await expect(panel(page).locator('tr[data-index="NIFTY 50"] td').first()).toHaveText('22,687.65', {timeout: 30_000});
    const outside = await page.evaluate(() => {
      const panelEl = document.querySelector('[data-testid="market-panel"]')!;
      // owner 4 Nov 2026: the status chips are in the header's one group (StatusChips), nowhere else (never the strip)
      const group = document.querySelector('[data-testid="status-chips"]')!;
      const chips = [...document.querySelectorAll('[data-chip="phase"],[data-chip="kite"],[data-chip="ws"],[data-chip="ready"],[data-chip="data"],[data-chip="alerts"]')]
        .filter(el => !group.contains(el)).map(el => el.getAttribute('data-chip'));
      const inStrip = [...panelEl.querySelectorAll('[data-chip]')].map(el => el.getAttribute('data-chip'));
      // the header outside its chips group: the pages, tabs and clock, never an index price
      const hdrEl = (document.querySelector('[data-testid="shell-header"]') as HTMLElement).cloneNode(true) as HTMLElement;
      hdrEl.querySelector('[data-testid="status-chips"]')?.remove();
      const hdr = hdrEl.textContent || '';
      return {chips, inStrip, hdrMoney: /₹|Rs\b|risk|NIFTY|SENSEX|VIX|No orders|Kite (OK|logged|STALE)|IN SESSION|CLOSED/i.test(hdr)};
    });
    expect(outside.chips, `${path}: status chips only in the header group`).toEqual([]);
    expect(outside.inStrip, `${path}: no status chip in the Market strip`).toEqual([]);
    expect(outside.hdrMoney, `${path}: no index prices in the header`).toBe(false);
  }
});

test('T-1399 Alert box: stop pinned on top, then newest first; new idea to decide; Seen acknowledges and folds it', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  const posts: string[] = [];
  await mockShell(page, {onRequest: r => { if (r.method() === 'POST') posts.push(new URL(r.url()).pathname); }});
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/backtesting');
  await openAlerts(page);
  const box = page.getByTestId('alert-box');
  await expect(box.locator('[data-alert]').first(), 'the poll starts within 1.5 s').toBeVisible({timeout: 20_000});
  const items = await box.getByTestId('alert-list').locator('[data-alert]').evaluateAll(els => els.map(e => [(e as HTMLElement).dataset.tier, e.querySelector('b')!.textContent]));
  expect(items[0], 'the stop on your money is pinned on top').toEqual(['crit', 'YOUR STOP']);
  expect(items.map(i => i[1])).toEqual(expect.arrayContaining(['TARGET', 'NEW IDEA']));
  await expect(box.getByTestId('alert-count')).toHaveText(String(items.length));
  const stop = box.locator('[data-alert="k-stop"]');
  await expect(stop).toContainText('AXISBANK25NOV1200PE');
  await expect(stop).toContainText('12:02 · 40 s');
  // T-2507: a stop on your trade opens that trade on Trades (the Desk has no trades lane)
  await expect(stop.getByRole('link', {name: 'Open in Trades'})).toHaveAttribute('href', '/personal-trades?trade=p1');
  await stop.getByRole('button', {name: 'Seen'}).click();
  await expect(box.locator('[data-alert="k-stop"]')).toHaveCount(0);
  await expect(box.locator('[data-fold="seen"]')).toHaveText('▸ Seen today (1)');
  await expect.poll(() => posts.filter(p => p.endsWith('/alerts/ack')).length).toBe(1);
  await expect(box.getByTestId('alert-checked')).toHaveText(/^Checked 12:0\d:\d\d · \d+ s$/);
});

test('T-1399 no layout shift from the shell across load and three polls', async ({page}) => {
  test.setTimeout(90_000);
  await page.clock.install({time: SHELL_NOW});
  await mockShell(page);
  await page.setViewportSize({width: 1366, height: 768});
  await page.addInitScript(() => {
    (window as any).__shifts = [];
    new PerformanceObserver(list => { for (const e of list.getEntries() as any[]) (window as any).__shifts.push({v: e.value,
      shell: e.sources.some((s: any) => s.node && s.node.closest && s.node.closest('[data-testid="shell-header"],[data-testid="shell-rail"]'))}); })
      .observe({type: 'layout-shift', buffered: true});
  });
  await page.goto('/ui-fixture');
  await expect(panel(page).locator('tr[data-index="NIFTY 50"] td').first()).toHaveText('22,687.65', {timeout: 30_000});
  for (let i = 0; i < 3; i++) await page.clock.runFor(15_000);
  const shifts = await page.evaluate(() => (window as any).__shifts);
  const total = shifts.reduce((s: number, x: {v: number}) => s + x.v, 0);
  expect(total, 'CLS on the one-layout page with the shell').toBeLessThanOrEqual(0.001);
});

test('T-1399 / T-2116 phone: the index ticker under the header; the alert icon opens the list full width (no bottom bar)', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.setViewportSize({width: LAYOUT.viewports.phone.w, height: LAYOUT.viewports.phone.h});
  await page.goto('/backtesting');
  await expect(panel(page).locator('tr[data-index="NIFTY 50"] td').first()).toHaveText('22,687.65', {timeout: 30_000});
  const f = await page.evaluate(() => {
    const hdr = document.querySelector('[data-testid="shell-header"]')!.getBoundingClientRect();
    const mkt = document.querySelector('[data-testid="market-panel"]')!.getBoundingClientRect();
    return {hdrBottom: hdr.bottom, mktTop: mkt.top, mktH: mkt.height, docW: document.documentElement.scrollWidth};
  });
  expect(Math.abs(f.mktTop - f.hdrBottom)).toBeLessThanOrEqual(1);
  // T-2764 (owner 4 Nov): on a phone the index row wraps to a second line inside the strip, never cut or scrolled
  expect(f.mktH, 'the strip is at most two touch rows').toBeLessThanOrEqual(2 * Math.max(LAYOUT.stripH, LAYOUT.touchTarget) + 1);
  expect(f.docW, 'no sideways page scroll').toBeLessThanOrEqual(LAYOUT.viewports.phone.w);
  await expect(page.getByTestId('alert-bar'), 'the bottom bar is retired').toHaveCount(0);
  await openAlerts(page);
  await expect(page.getByTestId('alert-list')).toBeVisible();
  expect(Math.round((await page.getByTestId('shell-rail').boundingBox())!.width)).toBe(LAYOUT.viewports.phone.w);
});


test('T-1399 page titles use the navigation names (T-678 / T-1011), sub-pages name their tab', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.setViewportSize({width: 1366, height: 768});
  for (const [route, title] of [['/personal-trades', 'Trades'], ['/market-insight', 'Options'], ['/insight', 'Options'], ['/chart', 'Charts'],
    ['/orchestrator', 'Desk'], ['/backtesting', 'Backtest'], ['/system', 'System'], ['/portfolio', 'Trades · Holdings'],
    ['/paper-ledger', 'Backtest · Paper'], ['/ai', 'System · AI'], ['/ai/news', 'News']] as const) {
    const response = await page.goto(route, {waitUntil: 'domcontentloaded'});
    expect(response?.status(), `${route} document response`).toBeLessThan(400);
    await expect(page, route).toHaveTitle(`${title} · MarketMind`);
  }
});
