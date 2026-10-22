import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

test('T-1102 board maps five stages, hides retired rows, and shows ten newest with search', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 900});
  await page.clock.setFixedTime(new Date('2026-10-22T10:00:00+05:30'));
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === appOrigin && (url.pathname.startsWith('/_next/') || url.pathname === '/development' || url.pathname === '/favicon.ico')) return route.continue();
    if (url.pathname.endsWith('/development/board')) {
      const states = ['TODO', 'IN PROGRESS', 'IN REVIEW', 'READY TO DEPLOY', 'BLOCKED', 'DONE', 'UNKNOWN'];
      const items = states.flatMap((state, stage) => Array.from({length: 14}, (_, index) => ({
        id: `T-${stage * 100 + index + 1}`, title: `${state} newest ${index + 1}`, owner: 'Codex', reviewer: 'Claude',
        priority: 'P2', state, category: 'TASK', reported_status: state, scope: 'Fixed board fixture',
      })));
      items.push({id: 'T-900', title: 'Retired superseded item', state: 'SUPERSEDED', category: 'TASK', owner: 'Codex'});
      items.push({id: 'T-901', title: 'Retired dropped item', state: 'TODO', reported_status: 'DROPPED', category: 'TASK', owner: 'Codex'});
      return route.fulfill({json: {items, task_count: items.length, done_count: 14, source: 'fixture', updated_at: '2026-10-22T04:25:00Z'}});
    }
    return route.fulfill({json: {items: [], status: 'UNAVAILABLE', reason: 'not used by this fixture'}});
  });

  await page.goto('/development');
  const root = page.locator('[data-development-board]');
  for (const name of ['In progress', 'Done today', 'Blocked']) {
    await expect(root.getByRole('heading', {name: new RegExp(`^${name} 14$`)})).toBeVisible();
  }
  await expect(root.getByRole('heading', {name: /^In review 28$/})).toBeVisible();
  await expect(root.getByRole('heading', {name: /^To do 28$/})).toBeVisible();
  await expect(root.getByText('Unclassified')).toHaveCount(0);
  await expect(root.getByText('Retired superseded item')).toHaveCount(0);
  await expect(root.getByText('Retired dropped item')).toHaveCount(0);
  await expect(root.getByText('Showing newest 10 of 14').first()).toBeVisible();
  await expect(root.getByText('T-314 · P2', {exact: true})).toBeVisible();
  await expect(root.getByText('T-305 · P2', {exact: true})).toBeVisible();
  await expect(root.getByText('T-304 · P2', {exact: true})).toHaveCount(0);

  await root.getByRole('textbox', {name: 'Search tasks'}).fill('newest 1');
  await expect(root.getByText('42 matching tasks/reviews')).toBeVisible();
  await expect(root.getByText('Retired superseded item')).toHaveCount(0);
});
