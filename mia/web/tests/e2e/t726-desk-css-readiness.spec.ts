import {expect, test} from './support/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {BASE_URL} from './support/env';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const deskFile = (name: string) => path.resolve(process.cwd(), '../../mia/orchestrator/dashboard', name);

test('Desk v2 stays hidden until its stylesheet has loaded', async ({page}) => {
  const css = readFileSync(deskFile('desk-v2.css'), 'utf8');
  // T-1607 root cause: desk-v2.js grew a hard need for desk-view.js (V.PHONE_TABS, T-1601 part B) while this spec kept
  // its own hand-written script list; it now loads the Desk's scripts in index.html's own order, so a new dependency
  // of the page is a dependency here too
  const html = readFileSync(deskFile('index.html'), 'utf8');
  const DESK = ['desk-format.js', 'desk-poll.js', 'desk-rows.js', 'desk-model.js', 'desk-view.js', 'desk-v2.js'];
  const order = [...html.matchAll(/<script src="\/?([\w.-]+\.js)"/g)].map(m => m[1]).filter(n => DESK.includes(n));
  expect(order).toEqual(DESK);
  const scripts = order.map(name => readFileSync(deskFile(name), 'utf8'));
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
  for (const content of scripts) await page.addScriptTag({content});
  await cssStarted;
  const root = page.locator('#desk-v2');
  await expect(root).toHaveCount(1);
  await expect(root).toBeHidden();
  releaseCss();
  await expect(root).toBeVisible();
  await expect(root).not.toHaveAttribute('data-css-load', 'failed');
});
