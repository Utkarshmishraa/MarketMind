import {readFile} from 'node:fs/promises';
import path from 'node:path';
import {expect, test} from './support/test';

test('T-739 runtime Orchestrator page has no sample-chart controls', async ({page}) => {
  const htmlPath = path.resolve(process.cwd(), '../../../orchestrator/dashboard/index.html');
  const html = await readFile(htmlPath, 'utf8');
  await page.setContent(html);

  await expect(page.locator('#sample-option-charts')).toHaveCount(0);
  await expect(page.locator('#sample-chart-label')).toHaveCount(0);
});
