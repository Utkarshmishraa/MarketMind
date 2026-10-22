import {test, expect} from './support/test';

// Chromium's default headless flag hides native scrollbars; render them to exercise the draggable thumb.
test.use({launchOptions: {ignoreDefaultArgs: ['--hide-scrollbars']}});

for (const theme of ['dark', 'light']) {
  test(`scrollbars follow the ${theme} theme and overflowing content still scrolls`, async ({page}) => {
    await page.clock.setFixedTime(new Date('2026-10-22T06:00:00Z'));
    await page.route('**/api/news**', route => route.fulfill({json: {items: [], total: 0}}));
    await page.goto('/ai/news');
    await page.evaluate(theme => {
      document.documentElement.dataset.theme = theme;
      const box = document.createElement('section');
      box.id = 'scroll-fixture'; box.tabIndex = 0; box.setAttribute('aria-label', 'SIMULATED scrollable card');
      box.style.cssText = 'position:fixed;left:30px;top:80px;width:300px;height:220px;overflow:auto;background:var(--surface);color:var(--text);z-index:100;padding:12px;border:1px solid var(--border-strong)';
      box.innerHTML = '<h2>SIMULATED scrollable card</h2>' + Array.from({length: 30}, (_, i) => '<p>Fixture row ' + (i + 1) + '</p>').join('');
      document.body.append(box);
    }, theme);
    const box = page.getByRole('region', {name: 'SIMULATED scrollable card'});
    const appearance = await box.evaluate(element => {
      const style = getComputedStyle(element);
      return {width: style.scrollbarWidth, colours: style.scrollbarColor, track: style.backgroundColor,
        overflow: style.overflowY, canScroll: element.scrollHeight > element.clientHeight};
    });
    expect(appearance.width).toBe('thin');
    expect(appearance.colours).not.toBe('auto');
    expect(appearance.colours).toContain(appearance.track);
    expect(appearance.overflow).toBe('auto');
    expect(appearance.canScroll).toBe(true);
    await box.focus();
    await page.keyboard.press('PageDown');
    await expect.poll(() => box.evaluate(element => element.scrollTop)).toBeGreaterThan(0);
    await box.evaluate(element => {element.scrollTop = 0;});
    await box.hover();
    await page.mouse.wheel(0, 300);
    await expect.poll(() => box.evaluate(element => element.scrollTop)).toBeGreaterThan(100);
    await box.evaluate(element => {element.scrollTop = 0;});
    const rect = await box.boundingBox();
    await page.mouse.move(rect!.x + rect!.width - 4, rect!.y + 25);
    await page.mouse.down();
    await page.mouse.move(rect!.x + rect!.width - 4, rect!.y + 150, {steps: 8});
    await page.mouse.up();
    await expect.poll(() => box.evaluate(element => element.scrollTop)).toBeGreaterThan(0);
    await box.evaluate(element => {element.scrollTop = 0;});
    await expect(box).toHaveScreenshot(`t1376-scrollbar-${theme}.png`);
  });
}
