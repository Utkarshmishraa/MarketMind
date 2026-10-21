import {test, expect} from './support/test';

const FIXED_NOW = new Date('2026-10-19T10:00:00+05:30');
const ROUTES = [
  '/', '/dashboard', '/personal-trades', '/market-insight', '/chart', '/ai', '/ai/news', '/portfolio',
  '/session', '/settings', '/system', '/batches', '/development', '/insight', '/audit',
  '/backtesting', '/ledger-maintenance', '/kite-callback', '/orchestrator',
];
const ROUTE_GROUPS = [ROUTES.slice(0, 6), ROUTES.slice(6, 12), ROUTES.slice(12)];

async function useFixtures(page: import('@playwright/test').Page) {
  await page.clock.setFixedTime(FIXED_NOW);
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url());
    const fixture = url.pathname === '/api/data-sources'
      ? {selection: {indices: 'SIMULATED'}}
      : url.pathname === '/api/broker/kite/status'
        ? {connected: false, tokenExpired: false, tokenUnverified: false, hasCredentials: false}
        : {mode: 'SIMULATED', status: 'UNKNOWN', items: [], checks: [], symbols: [], alerts: []};
    return route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(fixture),
  });
  });
}

test('desktop navigation has nine page tabs and the clock, with no More dropdown at 1366 or 1673', async ({page}) => {
  await useFixtures(page);
  const expectedTabs = [
    ['Dashboard', 'Dashboard'], ['Desk', 'Desk'], ['Trades', 'Trades'], ['Insight', 'Insight'],
    ['Charts', 'Charts'], ['AI', 'AI'], ['Backtest', 'Backtest'], ['System', 'System'], ['Development board', 'Dev board'],
  ];
  for (const width of [1280, 1366, 1673]) {
    await page.setViewportSize({width, height: 900});
    await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
    const tabs = page.getByRole('navigation', {name: 'Page tabs'});
    await expect(tabs).toBeVisible();
    const headerClock = page.locator('[data-shell="app"] > header [data-chip="clock"]');
    await expect(headerClock).toContainText('10:00:00 IST');
    await expect(page.locator('[data-shell="app"] > footer [data-chip="clock"]')).toHaveCount(0);
    await expect(tabs.locator('a')).toHaveCount(9);
    for (const [name, visibleText] of expectedTabs) {
      const tab = tabs.getByRole('link', {name, exact: true});
      await expect(tab).toBeVisible();
      await expect(tab).toHaveText(visibleText);
    }
    await expect(tabs.getByRole('button', {name: /More/})).toHaveCount(0);
    await expect.poll(() => tabs.evaluate((el) => el.scrollWidth <= el.clientWidth ? 'fits' : JSON.stringify([...document.querySelectorAll('[data-testid="shell-brand"], nav[aria-label="Page tabs"], [data-testid="shell-header-status"] > *, [data-testid="shell-header-status"] > a > *')]
      .map(e => `${(e as HTMLElement).dataset.chip || e.tagName}:${Math.round(e.getBoundingClientRect().width)}:${(e.textContent || '').slice(0, 24)}`))), {message: `all tabs fit at ${width}`}).toBe('fits');
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const footer = page.locator('[data-shell="app"] > footer');
    await expect.poll(() => footer.evaluate((el) => el.getBoundingClientRect().height)).toBeLessThanOrEqual(60);
    const [statusRect, secondaryRect] = await Promise.all([
      footer.locator('[data-testid="shell-strip"]').evaluate((el) => {
        const rect = el.getBoundingClientRect();
        return {top: rect.top, bottom: rect.bottom};
      }),
      footer.locator('nav[aria-label="Other pages"]').evaluate((el) => {
        const rect = el.getBoundingClientRect();
        return {top: rect.top, bottom: rect.bottom};
      }),
    ]);
    expect(Math.min(statusRect.bottom, secondaryRect.bottom) - Math.max(statusRect.top, secondaryRect.top),
      'status and secondary links share one footer line').toBeGreaterThan(0);
  }
});

test('desktop content reserves the rendered footer height', async ({page}) => {
  await useFixtures(page);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  const geometry = await page.locator('[data-shell="app"]').evaluate((shell) => {
    const style = getComputedStyle(shell);
    const header = shell.querySelector(':scope > header')!.getBoundingClientRect();
    const content = shell.querySelector(':scope > .app-content')!.getBoundingClientRect();
    const footer = shell.querySelector(':scope > footer')!.getBoundingClientRect();
    return {
      reservedHeader: parseFloat(style.getPropertyValue('--shell-header-height')),
      reservedFooter: parseFloat(style.getPropertyValue('--shell-footer-height')),
      header: header.height,
      content: content.height,
      footer: footer.height,
      gap: footer.top - content.bottom,
    };
  });
  expect(geometry.header, 'header reservation matches the rendered header').toBeCloseTo(geometry.reservedHeader, 0);
  expect(geometry.footer, 'footer reservation matches the rendered one-line footer').toBeCloseTo(geometry.reservedFooter, 0);
  expect(geometry.gap, 'the content ends at the footer without overlap').toBeCloseTo(0, 0);
});

test('footer stays within its reservation in comfort density and keeps the help button clear', async ({page}) => {
  await useFixtures(page);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  await page.evaluate(() => document.documentElement.setAttribute('data-density', 'comfort'));
  const layout = await page.locator('[data-shell="app"]').evaluate((shell) => {
    const footer = shell.querySelector(':scope > footer')!;
    const footerBox = footer.getBoundingClientRect();
    const helpBox = document.querySelector('.page-learning-help')?.getBoundingClientRect();
    const version = footer.querySelector('[data-testid="marketmind-version"]')!;
    const whyHeights = [...footer.querySelectorAll('button[aria-label^="Why:"]')].map((button) => button.getBoundingClientRect().height);
    const original = version.textContent;
    const widths = ['dev', '12345678', '0123456789abcdef0123456789abcdef01234567'].map((text) => {
      version.textContent = text;
      return version.getBoundingClientRect().width;
    });
    version.textContent = original;
    return {
      reserved: parseFloat(getComputedStyle(shell).getPropertyValue('--shell-footer-height')),
      footer: footerBox.height,
      helpBottom: helpBox?.bottom ?? 0,
      footerTop: footerBox.top,
      versionWidths: widths,
      whyHeights,
    };
  });
  expect(layout.footer, 'comfort-mode controls fit the 28 px footer reservation (T-1170)').toBeLessThanOrEqual(28);
  expect(Math.max(...layout.whyHeights), 'comfort-mode why controls fit a footer row').toBeLessThanOrEqual(24);
  expect(layout.reserved, 'desktop footer reserves 28 px (T-1170)').toBe(28);
  expect(layout.helpBottom, 'the floating help button stays above the footer').toBeLessThanOrEqual(layout.footerTop);
  expect(new Set(layout.versionWidths).size, `version widths ${layout.versionWidths.join(', ')}`).toBe(1);
});

test('non-tab page status does not overlap footer version or links at 1366', async ({page}) => {
  await useFixtures(page);
  await page.setViewportSize({width: 1366, height: 768});
  for (const route of ['/portfolio', '/kite-callback']) {
    await page.goto(route, {waitUntil: 'domcontentloaded'});
    await page.evaluate(() => document.documentElement.setAttribute('data-density', 'comfort'));
    const geometry = await page.locator('[data-shell="app"] > footer').evaluate((footer) => {
      const strip = footer.querySelector('[data-testid="shell-strip"]')!;
      const links = footer.querySelector('nav[aria-label="Other pages"]')!;
      const meta = links.parentElement!;
      const line = strip.firstElementChild!;
      const stripBox = strip.getBoundingClientRect();
      const metaBox = meta.getBoundingClientRect();
      const linksBox = links.getBoundingClientRect();
      const versionBox = footer.querySelector('[data-testid="marketmind-version"]')!.getBoundingClientRect();
      const controlsBox = line.lastElementChild!.getBoundingClientRect();
      return {
        statusOverflow: line.scrollWidth > line.clientWidth,
        stripRight: stripBox.right,
        metaLeft: metaBox.left,
        controlsRight: controlsBox.right,
        versionLeft: versionBox.left,
        versionRight: versionBox.right,
        linksLeft: linksBox.left,
      };
    });
    expect(geometry.statusOverflow, `${route}: status fits its own footer area`).toBe(false);
    expect(geometry.controlsRight, `${route}: status controls end before the version`).toBeLessThanOrEqual(geometry.versionLeft + 1);
    expect(geometry.versionRight, `${route}: version ends before links`).toBeLessThanOrEqual(geometry.linksLeft + 1);
  }
});

test('phone footer controls stay inside the reserved footer row', async ({page}) => {
  await useFixtures(page);
  await page.setViewportSize({width: 390, height: 844});
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  const geometry = await page.locator('[data-shell="app"]').evaluate((shell) => {
    const footer = shell.querySelector(':scope > footer')!;
    const footerBox = footer.getBoundingClientRect();
    const controlsElement = footer.querySelector('[data-control="learn"]')!.parentElement! as HTMLElement;
    const controls = controlsElement.getBoundingClientRect();
    const mode = footer.querySelector('[data-chip="mode"]')!.getBoundingClientRect();
    const linksElement = footer.querySelector('nav[aria-label="Other pages"]')!;
    const links = linksElement.getBoundingClientRect();
    const meta = linksElement.parentElement!.getBoundingClientRect();
    const help = document.querySelector('.page-learning-help')?.getBoundingClientRect();
    return {
      reserved: parseFloat(getComputedStyle(shell).getPropertyValue('--shell-footer-height')),
      footer: footerBox.height,
      footerTop: footerBox.top,
      strip: footer.querySelector('[data-testid="shell-strip"]')!.getBoundingClientRect().height,
      meta: footer.querySelector('nav[aria-label="Other pages"]')!.parentElement!.getBoundingClientRect().height,
      linkHeight: links.height,
      helpBottom: help?.bottom ?? 0,
      controlsBottom: controls.bottom,
      controlsTop: controls.top,
      controlsWidth: controlsElement.clientWidth,
      controlsScrollWidth: controlsElement.scrollWidth,
      controlTargets: [...controlsElement.querySelectorAll('button')].map(button => {
        const box = button.getBoundingClientRect();
        return {width: box.width, height: box.height};
      }),
      modeTop: mode.top,
      modeBottom: mode.bottom,
      linksTop: links.top,
      metaTop: meta.top,
      footerBottom: footerBox.bottom,
    };
  });
  expect(geometry.reserved, 'phone footer reserves its measured content height (T-1141: session and Kite moved to the top bar)').toBe(175);
  expect(geometry.footer, `phone footer fits its ${geometry.reserved}px reservation; measured ${JSON.stringify(geometry)}`).toBeLessThanOrEqual(geometry.reserved);
  expect(geometry.controlsScrollWidth, 'all footer controls fit without horizontal overlap').toBeLessThanOrEqual(geometry.controlsWidth);
  expect(Math.min(...geometry.controlTargets.map(target => Math.min(target.width, target.height))),
    'phone footer controls have 44 px touch targets').toBeGreaterThanOrEqual(44);
  const phoneControls = page.locator('[data-shell="app"] > footer [data-testid="shell-strip"] button svg');
  await expect(phoneControls).toHaveCount(6);   // T-1141: sound is in the top bar
  for (const icon of await phoneControls.all()) await expect(icon).toBeVisible();
  await expect(page.locator('[data-shell="app"] > footer nav[aria-label="Other pages"]')).toBeHidden();
  expect(geometry.controlsBottom, 'controls fit above the footer metadata').toBeLessThanOrEqual(geometry.metaTop);
  expect(geometry.modeBottom, 'mode pill is above the controls').toBeLessThanOrEqual(geometry.controlsTop);
  expect(geometry.helpBottom, 'floating help stays above the footer').toBeLessThanOrEqual(geometry.footerTop);
  // T-1171 (owner 21 Oct, phone needed 50% zoom): the page fills the screen under the bar; the footer starts just below it
  expect(geometry.footerTop, 'footer starts at the bottom edge of the screen, one swipe away').toBe(844);
});

test('foldable inner screen keeps phone navigation and footer usable', async ({page}) => {
  await useFixtures(page);
  // The unfolded OnePlus Open is wider than a cover screen but still uses the compact phone shell.
  await page.setViewportSize({width: 720, height: 900});
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  await expect(page.getByRole('button', {name: 'Open page menu'})).toBeVisible();
  const layout = await page.locator('[data-shell="app"]').evaluate((shell) => {
    const footer = shell.querySelector(':scope > footer')!;
    const controlsElement = footer.querySelector('[data-control="learn"]')!.parentElement! as HTMLElement;
    const controls = controlsElement.getBoundingClientRect();
    const mode = footer.querySelector('[data-chip="mode"]')!.getBoundingClientRect();
    const linksElement = footer.querySelector('nav[aria-label="Other pages"]')!;
    const links = linksElement.getBoundingClientRect();
    const meta = linksElement.parentElement!.getBoundingClientRect();
    const footerBox = footer.getBoundingClientRect();
    return {
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: window.innerWidth,
      controlsBottom: controls.bottom,
      controlsWidth: controlsElement.clientWidth,
      controlsScrollWidth: controlsElement.scrollWidth,
      modeBottom: mode.bottom,
      linksTop: links.top,
      metaTop: meta.top,
      footerTop: footerBox.top,
      footerBottom: footerBox.bottom,
      footerHeight: footerBox.height,
    };
  });
  expect(layout.documentWidth, 'unfolded layout has no horizontal page overflow').toBeLessThanOrEqual(layout.viewportWidth);
  expect(layout.modeBottom, 'mode status stays above the footer controls').toBeLessThanOrEqual(layout.controlsBottom);
  expect(layout.controlsBottom, 'footer controls stay above footer metadata').toBeLessThanOrEqual(layout.metaTop);
  expect(layout.controlsScrollWidth, 'unfolded footer controls fit across one row').toBeLessThanOrEqual(layout.controlsWidth);
  expect(layout.footerTop, 'T-1171: footer starts at the bottom edge of the unfolded screen').toBe(900);
  expect(layout.footerHeight, `footer remains compact on the inner screen: ${JSON.stringify(layout)}`).toBeLessThanOrEqual(260);
});

test('intermediate widths switch to a menu without shell overlap', async ({page}) => {
  await useFixtures(page);
  for (const width of [800, 1024, 1100, 1279]) {
    await page.setViewportSize({width, height: 900});
    await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
    await expect(page.getByRole('button', {name: 'Open page menu'}), `${width}px navigation`).toBeVisible();
    await expect(page.getByRole('navigation', {name: 'Page tabs'})).toBeHidden();
    const geometry = await page.locator('[data-shell="app"]').evaluate((shell) => {
      const header = shell.querySelector(':scope > header')!.getBoundingClientRect();
      const content = shell.querySelector(':scope > .app-content')!.getBoundingClientRect();
      const footer = shell.querySelector(':scope > footer')!.getBoundingClientRect();
      return {
        width: document.documentElement.scrollWidth,
        viewport: window.innerWidth,
        headerBottom: header.bottom,
        contentTop: content.top,
        contentBottom: content.bottom,
        footerTop: footer.top,
        footerBottom: footer.bottom,
      };
    });
    expect(geometry.width, `${width}px page width`).toBeLessThanOrEqual(geometry.viewport);
    expect(geometry.contentTop, `${width}px content starts after the header`).toBeCloseTo(geometry.headerBottom, 0);
    expect(geometry.contentBottom, `${width}px content ends before the footer`).toBeCloseTo(geometry.footerTop, 0);
    expect(geometry.footerBottom, `${width}px footer stays on screen`).toBe(900);
  }
});

for (const [groupIndex, routes] of ROUTE_GROUPS.entries()) test(`footer is present on client pages ${groupIndex + 1}`, async ({page}) => {
  await useFixtures(page);
  await page.setViewportSize({width: 1366, height: 768});
  for (const [index, route] of routes.entries()) {
    const response = await page.goto(route, {waitUntil: 'domcontentloaded'});
    expect(response?.status(), `${route} document response`).toBeLessThan(400);
    const footer = page.locator('[data-shell="app"] > footer');
    await expect(footer, route).toBeVisible();
    const status = footer.getByRole('region', {name: 'Status'});
    await expect(status, `${route}: status is in the footer`).toBeVisible();
    await expect(status.locator('[data-chip="mode"]'), `${route}: mode status`).toBeVisible();
    // T-1141 (owner 20 Oct): session, Kite, WS, sound and alerts are in the top bar on every page, never in the footer
    for (const chip of ['phase', 'kite', 'ws', 'alerts']) {
      await expect(page.locator(`[data-shell="app"] > header [data-chip="${chip}"]`), `${route}: ${chip} in the top bar`).toBeVisible();
      await expect(footer.locator(`[data-chip="${chip}"]`), `${route}: no ${chip} in the footer`).toHaveCount(0);
    }
    if (groupIndex === 0 && index === 0) {
      await expect(status.locator('[data-chip="data"]'), `${route}: mocked data-source status`).toBeVisible();
    }
    await expect(page.locator('[data-shell="app"] > header [data-control="sound"]'), `${route}: sound in the top bar`).toBeVisible();
    for (const control of ['learn', 'tour', 'help']) {
      await expect(footer.locator(`[data-control="${control}"]`), `${route}: ${control} control`).toBeVisible();
    }
    await expect(footer.getByTestId('marketmind-version'), `${route}: version is in the footer`).toBeVisible();
    await expect(footer.getByRole('navigation', {name: 'Other pages'}), `${route}: secondary links are in the footer`).toBeVisible();
  }
  if (groupIndex !== 0) return;
  const sound = page.locator('[data-shell="app"] > header [data-control="sound"]');
  await expect(sound).toHaveAttribute('data-live', 'true');
  await sound.click();
  await expect(sound).toHaveAttribute('data-sound', 'on');
  await sound.click();
  await expect(sound).toHaveAttribute('data-sound', 'off');
  await expect(sound).toHaveAccessibleName('Sound off');
});

test('phone uses a compact page menu and keeps the footer visible', async ({page}) => {
  await useFixtures(page);
  await page.setViewportSize({width: 390, height: 844});
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  await expect(page).toHaveTitle('Dashboard · MarketMind');
  await expect(page.locator('[data-shell="app"] > footer')).toBeVisible();
  await expect(page.locator('[data-shell="app"] > header [data-chip="clock"]')).toContainText('10:00:00 IST');
  await expect(page.locator('[data-shell="app"] > footer [data-chip="clock"]')).toHaveCount(0);
  const menu = page.getByRole('button', {name: 'Open page menu'});
  await expect(menu).toBeVisible();
  await expect(page.locator('[data-shell="app"] > header [data-control="sound"]')).toHaveAttribute('data-live', 'true');
  await menu.click();
  const dialog = page.getByRole('dialog', {name: 'Pages'});
  await expect(dialog.getByRole('link', {name: 'Trades', exact: true})).toBeVisible();
  await expect(dialog.getByRole('link', {name: 'Insight', exact: true})).toBeVisible();
  for (const label of ['Portfolio', 'System']) {
    await expect(dialog.getByRole('link', {name: label, exact: true})).toBeVisible();
  }
});
