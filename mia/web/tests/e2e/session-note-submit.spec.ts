import {test, expect} from './support/test';
import {PAGES} from './support/sweep-pages';

const checks = PAGES.find(page => page.path === '/system?view=checks')!;

test('System check note stays available while its save is pending', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(checks.when));
  await checks.mock(page);

  let releaseSave!: () => void;
  let requestStarted!: () => void;
  const held = new Promise<void>(resolve => { releaseSave = resolve; });
  const started = new Promise<void>(resolve => { requestStarted = resolve; });
  let saved: {text: string; category: string; recorded_at: string} | null = null;
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/session/notes', async route => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      requestStarted();
      await held;
      saved = {...body, recorded_at: new Date(checks.when).toISOString()};
      return route.fulfill(json({ok: true}));
    }
    return route.fulfill(json({items: saved ? [saved] : []}));
  });

  await page.goto(checks.path);
  const notes = page.getByRole('region', {name: 'Notes for the evening review'});
  const input = notes.getByRole('textbox', {name: 'What did you see?'});
  await input.fill('opening range held');
  const save = notes.getByRole('button', {name: 'Save note'});
  await save.click();
  await started;
  try {
    await expect(notes.getByRole('button', {name: 'Saving…'})).toBeDisabled();
    await expect(input).toHaveValue('opening range held');
  } finally {
    releaseSave();
  }
  await expect(input).toHaveValue('');
  await expect(notes.getByRole('button', {name: 'Save note'})).toBeEnabled();
  await expect(notes).toContainText('opening range held');
});
