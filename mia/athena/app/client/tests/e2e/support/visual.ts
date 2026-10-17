// T-618 visual regression: Playwright toHaveScreenshot baselines of the main pages on each spec's SIMULATED fixture data
// (every backend call mocked, fixed clock, animations and the caret off), at the 1366x768 laptop and the 1673x908 live
// machine. Baselines live in tests/e2e/__screenshots__/ and are rendered by Linux Chromium (the release gate's browser);
// other platforms skip these tests instead of writing a baseline that would differ by fonts. Tolerance: see
// playwright.config.ts (expect.toHaveScreenshot). A baseline update needs a stated reason (tests/e2e/README.md).
import {expect, test, type Page} from './test';

export const VISUAL_SIZES = [[1366, 768], [1673, 908]] as const;
export const VISUAL = {tag: '@visual'};

export function linuxOnly() {
  test.skip(process.platform !== 'linux', 'visual baselines are rendered by Linux Chromium (the release gate)');
}

/** Wait until the page is still (fonts loaded, no hover, no dev overlay), then compare the viewport with the baseline. */
export async function expectScreen(page: Page, name: string) {
  await page.addStyleTag({content: 'nextjs-portal { display: none !important; }'});
  await page.mouse.move(0, 0);
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  await expect(page).toHaveScreenshot(`${name}.png`, {mask: [page.getByTestId('marketmind-version')]});
}
