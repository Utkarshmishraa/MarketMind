import {expect, test} from './support/test';
import {AT, MONITOR, mockBackends} from './support/dashboard-fixtures';

test.use({hasTouch: true, isMobile: true});

test('T-2045 phone KPI cards grow to show all label, age, value and change text', async ({page}) => {
  const width = 384;
  await page.setViewportSize({width, height: 723});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR);
  await page.goto('/dashboard');

  const strip = page.locator('.ui-kpis');
  await expect(strip.locator('.ui-kpi').first()).toBeVisible();
  const clipping = await strip.locator('.ui-kpi').evaluateAll(cards => cards.map(card => ({
    text: card.innerText,
    rect: card.getBoundingClientRect().toJSON(),
    scrollHeight: card.scrollHeight,
    clientHeight: card.clientHeight,
    clipped: [...card.querySelectorAll('*')].filter(el => {
      const style = getComputedStyle(el);
      return ((style.overflowY === 'hidden' || style.overflowY === 'clip') && el.scrollHeight > el.clientHeight)
        || ((style.overflowX === 'hidden' || style.overflowX === 'clip') && el.scrollWidth > el.clientWidth);
    }).map(el => el.textContent),
  })));
  expect(clipping.length).toBeGreaterThan(0);
  for (const card of clipping) {
    expect(card.scrollHeight, `card content fits: ${JSON.stringify(card)}`).toBeLessThanOrEqual(card.clientHeight);
    expect(card.clipped, `no descendant text is clipped: ${card.text}`).toEqual([]);
    expect(card.rect.x).toBeGreaterThanOrEqual(0);
    expect(card.rect.width).toBeLessThanOrEqual(width);
  }
  const rail = await strip.evaluate(el => ({scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, overflowX: getComputedStyle(el).overflowX}));
  expect(rail.overflowX).toBe('auto');
  expect(rail.scrollWidth).toBeGreaterThanOrEqual(rail.clientWidth);
});
