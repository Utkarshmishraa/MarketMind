import {expect, test} from './support/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {BASE_URL} from './support/env';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const deskFile = (name: string) => path.resolve(process.cwd(), '../../mia/orchestrator/dashboard', name);

test('Desk v2 stays hidden until its stylesheet has loaded', async ({page}) => {
  const css = readFileSync(deskFile('desk-v2.css'), 'utf8');
  const format = readFileSync(deskFile('desk-format.js'), 'utf8');
  const model = readFileSync(deskFile('desk-model.js'), 'utf8');
  const desk = readFileSync(deskFile('desk-v2.js'), 'utf8');
  // index.html loads the shared poller before desk-v2.js (T-586 follow-up: the Desk has no poller of its own)
  const poll = readFileSync(deskFile('desk-poll.js'), 'utf8');
  let markStarted!: () => void;
  let releaseCss!: () => void;
  const cssStarted = new Promise<void>(resolve => { markStarted = resolve; });
  const cssRelease = new Promise<void>(resolve => { releaseCss = resolve; });
  await page.route('**/desk-v2.css', async route => {
    markStarted();
    await cssRelease;
    await route.fulfill({status: 200, contentType: 'text/css', body: css});
  });
  await page.setContent(`<!doctype html><html><head><base href="${BASE_URL}/"></head><body><div id="app"></div></body></html>`);
  await page.evaluate(() => { (window as any).MIA_DESK_V2_ON = true; });
  await page.addScriptTag({content: format});
  await page.addScriptTag({content: model});
  await page.addScriptTag({content: poll});
  await page.addScriptTag({content: desk});
  await cssStarted;
  const root = page.locator('#desk-v2');
  await expect(root).toHaveCount(1);
  await expect(root).toBeHidden();
  releaseCss();
  await expect(root).toBeVisible();
  await expect(root).not.toHaveAttribute('data-css-load', 'failed');
});
