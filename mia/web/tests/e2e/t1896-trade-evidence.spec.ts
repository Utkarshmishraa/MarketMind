import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

test('T-1896 a trade row shows its evidence state and reason without marking it urgent', async ({page}) => {
  const snapshot = JSON.parse(JSON.stringify(fx.snapshot));
  const active = snapshot.active as Array<Record<string, unknown>>;
  const position = active.find(row => row.position_id);
  expect(position).toBeTruthy();
  position.evidence = {state: 'SUPPORTED', reason: 'The entry direction matches your recorded alert.'};
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? snapshot : undefined)});
  await readyNew(page);
  const row = page.locator(`[data-testid="desk-row"][data-pos="${position.position_id}"]`);
  const evidence = row.getByTestId('trade-evidence');
  await expect(evidence).toHaveText('Evidence · Supported');
  await expect(evidence).toHaveAttribute('title', 'Supported: The entry direction matches your recorded alert.');
  await expect(row).toHaveAttribute('aria-label', /Trade evidence: Supported\. The entry direction matches your recorded alert\./);
  await expect(row).toHaveAttribute('data-urgency', 'info');
});
