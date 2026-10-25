import {expect, test} from './support/test';
import {ALERTS_VIEW, mockShell, SHELL_NOW} from './support/shell-fixtures';

const AUDIO_STUB = `(() => {
  class Param { setValueAtTime() {} linearRampToValueAtTime() {} set value(v) {} }
  class Node { connect() {} }
  class Osc extends Node { constructor() { super(); this.frequency = new Param(); } start() {} stop() {} }
  class Gain extends Node { constructor() { super(); this.gain = new Param(); } }
  class Ctx { constructor() { this.state = 'running'; this.currentTime = 0; this.destination = new Node(); }
    resume() { return Promise.resolve(); } createOscillator() { return new Osc(); } createGain() { return new Gain(); } }
  window.AudioContext = Ctx; window.webkitAudioContext = Ctx;
})();`;

test('T-1298 a coins sound names its source, stays in today’s list, and opens the Desk focus', async ({page}) => {
  await page.addInitScript(AUDIO_STUB);
  await page.clock.install({time: new Date(SHELL_NOW)});
  const alerts = {...ALERTS_VIEW, alerts: [
    {...ALERTS_VIEW.alerts[1], event_at: new Date(SHELL_NOW.getTime() - 15_000).toISOString()},
  ]};
  await mockShell(page, {alerts});
  await page.goto('/backtesting');
  await page.locator('body').click({position: {x: 4, y: 4}});  // the browser's one user gesture unlocks WebAudio
  await page.clock.runFor(1600);                               // the fixed shell clock reaches its first mocked poll

  const line = page.getByTestId('last-sound');
  await expect(line).toBeVisible();
  await expect(line).toContainText('KALYANKJIL25OCT530PE');
  await expect(line).toContainText('IST');
  await expect(line.getByRole('link')).toHaveAttribute('href', '/orchestrator?focus=k-t1');

  const history = page.getByTestId('sound-history');
  await history.locator('summary').click();
  await expect(history).toContainText('Sounds today (1)');
  await expect(history.locator('[data-sound-entry="coins"]')).toContainText('Target');
  await history.getByRole('link', {name: 'Open on Desk'}).click();
  await expect(page).toHaveURL(/\/orchestrator\?focus=k-t1/);
});

// T-1895 (root cause of the lost Seen / contract clicks in t1394-shell and t1475): the line was drawn ABOVE the alert list,
// so the gesture that unlocks audio played the waiting sound and inserted the line between mousedown and mouseup: the
// list moved down and the click landed on nothing. The line now sits under the list; a sound never moves an alert.
test('T-1298 the last-sound line appears without moving the alert list', async ({page}) => {
  await page.addInitScript(AUDIO_STUB);
  await page.clock.install({time: new Date(SHELL_NOW)});
  const alerts = {...ALERTS_VIEW, alerts: [
    {...ALERTS_VIEW.alerts[1], event_at: new Date(SHELL_NOW.getTime() - 15_000).toISOString()},
  ]};
  await mockShell(page, {alerts});
  await page.goto('/backtesting');
  await page.clock.runFor(1600);                               // the first poll draws the list; no gesture yet: no sound
  const row = page.getByTestId('alert-list').locator('[data-alert="k-t1"]');
  await expect(row).toBeVisible();
  await expect(page.getByTestId('last-sound')).toHaveCount(0);
  const before = (await row.boundingBox())!;
  await page.locator('body').click({position: {x: 4, y: 4}});  // the user gesture unlocks WebAudio: the waiting sound plays
  await page.clock.runFor(1600);
  await expect(page.getByTestId('last-sound')).toBeVisible();
  const after = (await row.boundingBox())!;
  expect(after.y, 'the alert row did not move when the sound line appeared').toBe(before.y);
});
