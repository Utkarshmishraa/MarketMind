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

test('T-2052: the first alert-button action runs before audio unlock and only once', async ({page}) => {
  await page.addInitScript(AUDIO_STUB);
  await page.addInitScript(() => {
    (window as Window & {__infoFoldClicks?: number}).__infoFoldClicks = 0;
    document.addEventListener('click', event => {
      if ((event.target as Element | null)?.closest?.('[data-fold="info"]')) {
        (window as Window & {__infoFoldClicks?: number}).__infoFoldClicks!++;
      }
    }, true);
  });
  await page.clock.install({time: SHELL_NOW});
  await mockShell(page, {alerts: ALERTS_VIEW});
  await page.goto('/backtesting');
  await page.clock.runFor(1600); // wait for the first mocked alert read while audio is still blocked
  await openAlerts(page); // dispatched click opens the rail without consuming a user gesture
  expect(await page.evaluate(() => (window as Window & {__audioResumes?: number}).__audioResumes || 0)).toBe(0);
  const action = page.locator('[data-fold="info"]'); // below the pending sound's insertion point
  const rect = (await action.boundingBox())!;
  await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2);
  await page.mouse.down(); // pointerdown unlock flushes the pending sound and moves this button on the old behavior
  await page.clock.runFor(50);
  expect(await page.evaluate(() => (window as Window & {__audioResumes?: number}).__audioResumes || 0)).toBe(0);
  await expect(action).toHaveAttribute('aria-expanded', 'false');
  await page.mouse.up(); // the first real pointer gesture on this page
  await expect(action).toHaveAttribute('aria-expanded', 'true');
  expect(await page.evaluate(() => (window as Window & {__infoFoldClicks?: number}).__infoFoldClicks)).toBe(1);
  await expect(page.locator('[data-sound-toggle]')).toHaveAttribute('data-sound', 'on');
  expect(await page.evaluate(() => (window as Window & {__audioResumes?: number}).__audioResumes)).toBe(1);
  expect(await page.evaluate(() => (window as Window & {__audioPlays?: number}).__audioPlays || 0)).toBeGreaterThan(0);
});
