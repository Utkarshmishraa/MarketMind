import {expect, test} from './support/test';
import {mockBackends} from './support/chart-fixtures';

test.use({hasTouch: true, isMobile: true});

for (const viewport of [{width: 384, height: 723}, {width: 698, height: 616}]) {
  test(`T-2074 Charts page reveals its plot and Levels control at ${viewport.width}px`, async ({page}) => {
    await page.setViewportSize(viewport);
    await page.clock.setFixedTime(new Date('2026-10-08T06:11:58.000Z'));
    await mockBackends(page);
    await page.goto('/chart');

    await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
    const chartPage = page.locator('.ui-page[data-ui-page="Charts"]');
    const scrollState = await chartPage.evaluate(el => ({
      overflowY: getComputedStyle(el).overflowY,
      clientHeight: el.clientHeight,
      scrollHeight: el.scrollHeight,
    }));
    expect(['auto', 'scroll'], 'the phone Charts page must own vertical overflow').toContain(scrollState.overflowY);
    expect(scrollState.scrollHeight, 'the phone Charts page contains content below its viewport').toBeGreaterThan(scrollState.clientHeight + 1);

    const plot = page.getByTestId('live-chart-frame');
    await plot.evaluate(target => {
      const container = target.closest<HTMLElement>('.ui-page[data-ui-page="Charts"]')!;
      container.scrollTop += target.getBoundingClientRect().top - container.getBoundingClientRect().top;
    });
    const plotGeometry = await page.evaluate(() => {
      const pageEl = document.querySelector<HTMLElement>('.ui-page[data-ui-page="Charts"]')!;
      const plotEl = document.querySelector<HTMLElement>('[data-testid="live-chart-frame"]')!;
      const pageRect = pageEl.getBoundingClientRect();
      const plotRect = plotEl.getBoundingClientRect();
      return {
        scrollTop: pageEl.scrollTop,
        pageTop: pageRect.top,
        pageBottom: pageRect.bottom,
        plotTop: plotRect.top,
        plotBottom: plotRect.bottom,
        intersectsPage: plotRect.bottom > pageRect.top && plotRect.top < pageRect.bottom,
      };
    });
    expect(plotGeometry.scrollTop, 'scrolling to the plot moves the Charts page').toBeGreaterThan(0);
    expect(plotGeometry.intersectsPage, 'the plot enters the Charts page viewport').toBe(true);

    const levels = page.getByRole('button', {name: 'Levels and last 20 candles'});
    await levels.evaluate(target => {
      const container = target.closest<HTMLElement>('.ui-page[data-ui-page="Charts"]')!;
      container.scrollTop += target.getBoundingClientRect().top - container.getBoundingClientRect().top;
    });
    const levelsGeometry = await page.evaluate(() => {
      const pageEl = document.querySelector<HTMLElement>('.ui-page[data-ui-page="Charts"]')!;
      const levelsEl = [...document.querySelectorAll<HTMLButtonElement>('button')]
        .find(button => button.textContent?.trim() === 'Levels and last 20 candles')!;
      const pageRect = pageEl.getBoundingClientRect();
      const levelsRect = levelsEl.getBoundingClientRect();
      return {
        scrollTop: pageEl.scrollTop,
        pageTop: pageRect.top,
        pageBottom: pageRect.bottom,
        levelsTop: levelsRect.top,
        levelsBottom: levelsRect.bottom,
        intersectsPage: levelsRect.bottom > pageRect.top && levelsRect.top < pageRect.bottom,
      };
    });
    expect(levelsGeometry.scrollTop, 'scrolling to Levels moves the Charts page').toBeGreaterThan(0);
    expect(levelsGeometry.intersectsPage, 'the Levels control enters the Charts page viewport').toBe(true);

    const documentWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(documentWidth, 'the Charts page does not create document-level horizontal scrolling').toBeLessThanOrEqual(viewport.width + 1);
  });
}
