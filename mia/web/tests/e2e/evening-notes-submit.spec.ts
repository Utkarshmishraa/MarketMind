// T-2507 C (moved from System > Checks, session-note-submit): the evening note is written in Trades > History > Journal
// and evening notes, reached by its link /personal-trades?tab=history#evening-notes. The note stays in the box while the
// save is pending and shows in the list once saved. SIMULATED reads (support/trades-fixtures).
import {test, expect} from './support/test';
import {NOW, mockTrades} from './support/trades-fixtures';

test('the evening notes link opens the Journal, and a note stays available while its save is pending', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockTrades(page);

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
      saved = {...body, recorded_at: NOW.toISOString()};
      return route.fulfill(json(saved));
    }
    return route.fulfill(json({date: '2026-10-23', items: saved ? [saved] : []}));
  });

  await page.goto('/personal-trades?tab=history#evening-notes');
  const notes = page.getByRole('region', {name: 'Evening notes'});
  await expect(notes).toBeVisible();
  const input = notes.getByRole('textbox', {name: 'What did you see?'});
  await input.fill('opening range held');
  await notes.getByRole('button', {name: 'Save note'}).click();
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
