import {test, expect} from './support/test';
import {ALERTS_VIEW, SHELL_NOW, mockShell, openAlerts} from './support/shell-fixtures';

const AUDIO_STUB = `(() => {
  class Param { setValueAtTime() {} linearRampToValueAtTime() {} set value(v) {} }
  class Node { connect() {} }
  class Osc extends Node { constructor() { super(); this.frequency = new Param(); } start() { window.__audioPlays = (window.__audioPlays || 0) + 1; } stop() {} }
  class Gain extends Node { constructor() { super(); this.gain = new Param(); } }
  class Ctx { constructor() { this.state = 'suspended'; this.currentTime = 0; this.destination = new Node(); }
    resume() { window.__audioResumes = (window.__audioResumes || 0) + 1; return new Promise(resolve => setTimeout(() => { this.state = 'running'; resolve(); }, 25)); }
    createOscillator() { return new Osc(); } createGain() { return new Gain(); } }
  window.AudioContext = Ctx; window.webkitAudioContext = Ctx;
})();`;

test('T-2052: the first alert-button click snoozes once and unlocks audio', async ({page}) => {
  const posts: {path: string; body: Record<string, unknown>}[] = [];
  await page.addInitScript(AUDIO_STUB);
  await page.clock.install({time: SHELL_NOW});
  await mockShell(page, {alerts: ALERTS_VIEW});
  await page.route('**/api/orchestrator/alerts/**', async route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (req.method() === 'GET') return route.fallback();
    const body = req.postDataJSON() as Record<string, unknown>;
    posts.push({path: path.slice(path.lastIndexOf('/') + 1), body});
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, ack: {key: body.key, snoozed: true}})});
  });
  await page.goto('/backtesting');
  await page.clock.runFor(1600); // wait for the first mocked alert read while audio is still blocked
  await openAlerts(page); // dispatched click opens the rail without consuming a user gesture
  expect(await page.evaluate(() => (window as Window & {__audioResumes?: number}).__audioResumes || 0)).toBe(0);
  const row = page.locator('[data-testid="alert-list"] [data-alert="k-t1"]');
  await expect(row).toBeVisible();
  const action = row.locator('[data-control="snooze"][data-minutes="5"]');
  const rect = (await action.boundingBox())!;
  await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2);
  await page.mouse.down(); // let pointerdown unlock and flush the pending sound before the click event
  await page.clock.runFor(50);
  await page.mouse.up(); // the first real pointer gesture on this page
  await expect.poll(() => posts.length).toBe(1);
  expect(posts).toEqual([{path: 'snooze', body: expect.objectContaining({key: 'k-t1', minutes: 5})}]);
  await expect(page.locator('[data-sound-toggle]')).toHaveAttribute('data-sound', 'on');
  expect(await page.evaluate(() => (window as Window & {__audioResumes?: number}).__audioResumes)).toBe(1);
  expect(await page.evaluate(() => (window as Window & {__audioPlays?: number}).__audioPlays || 0)).toBeGreaterThan(0);
});
