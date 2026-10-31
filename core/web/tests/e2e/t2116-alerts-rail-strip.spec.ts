import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {ALERTS_VIEW, SHELL_NOW, mockShell, openAlerts} from './support/shell-fixtures';

// T-2116 / T-2117 (owner 29 Oct 2026): SIMULATED backends (support/shell-fixtures: 3 open alerts, 1 of them CRITICAL),
// fixed clock. The right alerts rail is CLOSED on load on every page and width; the header's alert icon shows the count
// (critical highlighted) and opens it; the icon again, Esc and a click outside close it; a waiting critical is still
// shown (the critical notice). The index prices are one thin strip directly under the header, never in the rail. The
// page menu is compact and never pushes the first content card below 300 px on a phone. Desk, Trades and Charts share
// the one rail (same component, same box). Fails on the old shell: the rail was always open with the Market panel in it.
const SIZES = [[384, 800], [LAYOUT.viewports.laptop.w, LAYOUT.viewports.laptop.h], [LAYOUT.viewports.desktop.w, LAYOUT.viewports.desktop.h]] as const;
const rail = (page: Page) => page.getByTestId('shell-rail');
const button = (page: Page) => page.getByTestId('alerts-button');

for (const [w, h] of SIZES) {
  test(`T-2116 at ${w}x${h}: rail closed on load, opens on the icon with the count, closes on Esc and outside; strip under the header`, async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/backtesting');
    await expect(page.getByTestId('market-panel').locator('tr[data-index="NIFTY 50"] td').first()).toHaveText('22,687.65', {timeout: 30_000});
    // closed on load, but the box is live inside it (alerts are read: the icon carries the count, critical highlighted)
    await expect(button(page).getByTestId('alerts-button-count')).toHaveText('3', {timeout: 30_000});
    await expect(button(page)).toHaveAttribute('data-tone', 'crit');
    await expect(button(page).getByTestId('alerts-button-critical')).toHaveText('1');
    await expect(button(page)).toHaveAttribute('aria-expanded', 'false');
    await expect(rail(page)).toBeHidden();
    await expect(page.getByTestId('alert-box')).toBeHidden();
    // a waiting critical is never hidden by the closed rail
    await expect(page.getByTestId('critical-notice')).toBeVisible();
    await expect(page.getByTestId('critical-notice')).toContainText('Critical alert');
    // T-2160: it lies over the Market strip, never over the page (over the page top it blocked drawer heads and card titles)
    const over = await page.evaluate(() => {
      const n = document.querySelector('[data-testid="critical-notice"]')!.getBoundingClientRect();
      const box = document.querySelector('.app-content')!.getBoundingClientRect();
      return {noticeBottom: n.bottom, pageTop: box.top};
    });
    expect(over.noticeBottom, 'the notice ends where the page starts').toBeLessThanOrEqual(over.pageTop + 1);

    // the strip: directly under the header, the full content width, thin; nothing of it in the rail
    const f = await page.evaluate(() => {
      const hdr = document.querySelector('[data-testid="shell-header"]')!.getBoundingClientRect();
      const mkt = document.querySelector('[data-testid="market-panel"]')!.getBoundingClientRect();
      return {hdrBottom: hdr.bottom, mktTop: mkt.top, mktH: mkt.height, mktW: mkt.width, inRail: Boolean(document.querySelector('[data-testid="shell-rail"] [data-testid="market-panel"]')),
        docScroll: document.documentElement.scrollWidth > innerWidth + 1};
    });
    expect(Math.abs(f.mktTop - f.hdrBottom), 'the strip starts at the header bottom').toBeLessThanOrEqual(1);
    expect(f.mktH, 'one thin row').toBeLessThanOrEqual(Math.max(LAYOUT.stripH, LAYOUT.touchTarget) + 1);
    expect(f.mktW, 'the page gets the full width').toBeGreaterThanOrEqual(w - 1);
    expect(f.inRail).toBe(false);
    expect(f.docScroll, 'no sideways page scroll').toBe(false);

    // open on the icon: the rail lies over the page at the breakpoint width (the full width on a phone)
    await button(page).click();
    await expect(rail(page)).toBeVisible();
    await expect(page.getByTestId('alert-box')).toBeVisible();
    await expect(page.getByTestId('alert-list').locator('[data-alert]')).toHaveCount(3);
    await expect(page.getByTestId('critical-notice')).toHaveCount(0);
    const railBox = (await rail(page).boundingBox())!;
    const want = w <= LAYOUT.bp.phone.maxWidth ? w : w >= 1600 ? LAYOUT.bp['1600'].box : LAYOUT.bp['1366'].box;
    expect(Math.abs(railBox.width - want), 'rail width').toBeLessThanOrEqual(1);
    // Esc closes and gives the focus back to the icon
    await page.keyboard.press('Escape');
    await expect(rail(page)).toBeHidden();
    await expect(button(page)).toBeFocused();
    // the icon again closes
    await button(page).click();
    await expect(rail(page)).toBeVisible();
    await button(page).click();
    await expect(rail(page)).toBeHidden();
    // a click outside closes
    await button(page).click();
    await expect(rail(page)).toBeVisible();
    await page.getByTestId('shell-header').locator('[data-chip="clock"]').click();
    await expect(rail(page)).toBeHidden();
    // nothing remembers it open: a reload starts closed
    await button(page).click();
    await page.reload();
    await expect(button(page).getByTestId('alerts-button-count')).toHaveText('3', {timeout: 30_000});
    await expect(rail(page)).toBeHidden();
  });
}

test('T-2116 the index row: moves on a narrow screen, holds on hover, still with reduced motion, static when it fits', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  // no waiting alert: a waiting critical's notice lies over this strip by design (T-2160), and since T-1999 the alerts are
  // read when the page starts, so it would be there before the hover (the old 1.5 s first read let the hover win a race)
  await mockShell(page, {alerts: {...ALERTS_VIEW, alerts: [], alerts_derived: [], active: []}});
  await page.setViewportSize({width: 384, height: 800});
  await page.emulateMedia({reducedMotion: 'no-preference'});   // the suite's default is reduce (playwright.config.ts)
  await page.goto('/backtesting');
  const ticker = page.getByTestId('index-ticker');
  await expect(ticker).toHaveAttribute('data-ticker', 'marquee', {timeout: 30_000});
  // the moving loop is two copies; only the first is read (no duplicate rows for screen readers or tests)
  await expect(page.locator('[data-testid="market-panel"] tr[data-index]')).toHaveCount(5);
  await expect(ticker.locator('table[data-copy="true"]')).toHaveAttribute('aria-hidden', 'true');
  await ticker.hover();
  await expect(ticker.locator('[class*="tickerTrack"]')).toHaveCSS('animation-play-state', 'paused');
  await page.emulateMedia({reducedMotion: 'reduce'});
  await expect(ticker).toHaveAttribute('data-ticker', 'scroll');
  await expect(ticker.locator('table[data-copy="true"]')).toHaveCount(0);
  await page.emulateMedia({reducedMotion: 'no-preference'});
  await page.setViewportSize({width: LAYOUT.viewports.desktop.w, height: LAYOUT.viewports.desktop.h});
  await expect(ticker).toHaveAttribute('data-ticker', 'static');
});

test('T-2117 phone: the compact menu (icons + short labels) never pushes the first content card below 300 px', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.setViewportSize({width: 384, height: 800});
  for (const path of ['/dashboard', '/personal-trades', '/system']) {
    await page.goto(path);
    await expect(page.getByTestId('market-panel')).toBeVisible({timeout: 30_000});
    await expect(page.locator('#shell-content .ui-card, #shell-content [data-card], #shell-content section').first(), `${path}: content drawn`).toBeVisible({timeout: 30_000});
    // the first visible block of page content (a KPI, a card or a section with words), not the menu
    const top = await page.evaluate(() => {
      const root = document.getElementById('shell-content')!;
      const blocks = [...root.querySelectorAll<HTMLElement>('.ui-kpi, .ui-card, [data-card], section, [role="status"]')]
        .filter(el => el.checkVisibility() && el.getBoundingClientRect().height > 16 && (el.innerText || '').trim());
      return Math.min(...blocks.map(el => el.getBoundingClientRect().top));
    });
    expect(top, `${path}: the first content block starts within 300 px`).toBeLessThanOrEqual(300);
    const chrome = await page.evaluate(() => document.getElementById('shell-content')!.getBoundingClientRect().top);
    expect(chrome, `${path}: header + strip leave the page the screen`).toBeLessThanOrEqual(2 * LAYOUT.touchTarget + Math.max(LAYOUT.stripH, LAYOUT.touchTarget) + 1);
    const links = page.getByTestId('shell-header').getByRole('navigation', {name: 'Pages'}).getByRole('link');
    for (const link of await links.all()) {
      await expect(link.locator('svg'), 'an icon').toHaveCount(1);
      expect((await link.innerText()).trim().length, 'a short label').toBeLessThanOrEqual(10);
      expect((await link.getAttribute('title'))?.length || 0, 'the long words are the tooltip').toBeGreaterThan(10);
    }
  }
});

test('T-2116 Desk, Trades and Charts share the one alerts rail: same component, same box, same behaviour', async ({page}) => {
  test.setTimeout(120_000);
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  for (const [w, h] of [[LAYOUT.viewports.laptop.w, LAYOUT.viewports.laptop.h], [384, 800]] as const) {
    await page.setViewportSize({width: w, height: h});
    const boxes: Record<string, unknown> = {};
    for (const path of ['/orchestrator', '/personal-trades', '/chart']) {
      await page.goto(path);
      await expect(rail(page), `${path}: closed on load`).toBeHidden();
      await expect(page.locator('[data-testid="shell-rail"]'), `${path}: one rail`).toHaveCount(1);
      await openAlerts(page);
      const b = (await rail(page).boundingBox())!;
      boxes[path] = [Math.round(b.x), Math.round(b.width), Math.round(b.height)];
      await page.keyboard.press('Escape');
      await expect(rail(page)).toBeHidden();
    }
    expect(boxes['/personal-trades'], `${w}: Trades rail = Desk rail`).toEqual(boxes['/orchestrator']);
    expect(boxes['/chart'], `${w}: Charts rail = Desk rail`).toEqual(boxes['/orchestrator']);
  }
});
