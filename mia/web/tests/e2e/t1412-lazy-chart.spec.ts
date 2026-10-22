import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {test, expect} from './support/test';
import {mockBackends, AT} from './support/dashboard-fixtures';
import {BASE_URL} from './support/env';
import audit from '../../../../tests/e2e/cls-check.cjs';

test('T-1412 chart code loads on demand behind a reserved frame', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  const manifest = JSON.parse(readFileSync(join(process.cwd(), '.next/react-loadable-manifest.json'), 'utf8'));
  const entries = Object.entries(manifest).filter(([name]) => name.includes('app/chart/page.jsx') && name.includes('ChartSwitch'));
  expect(entries, 'the page has a separate dynamic chart chunk').toHaveLength(1);
  const files = (entries[0][1] as {files: string[]}).files;
  let release!: () => void;
  const blocked = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/_next/static/chunks/**', async route => {
    if (files.some(file => route.request().url().endsWith('/_next/' + file))) await blocked;
    await route.continue();
  });
  try {
    await page.goto('/chart', {waitUntil: 'domcontentloaded'});
    const placeholder = page.getByLabel('Loading chart', {exact: true});
    await expect(placeholder).toBeVisible();
    const before = await placeholder.boundingBox();
    expect(before!.height, 'reserve the chart frame before its JS arrives').toBeGreaterThan(500);
    release();
    const chart = page.getByTestId('chart');
    await expect(chart).toBeVisible();
    const after = await chart.boundingBox();
    expect(after!.width).toBe(before!.width);
    expect(after!.height).toBe(before!.height);
    await expect(placeholder).toHaveCount(0);
  } finally { release(); }
});

test('T-1412 chart startup also stays within the CLS budget at 1920x1080', async ({page}) => {
  const result = await audit.audit(page, BASE_URL, '/chart', {width: 1920, height: 1080});
  expect(result.browserErrors).toEqual([]);
  expect(result.writes).toEqual([]);
  expect(result.metrics.cls, JSON.stringify(result.metrics.largestShifts)).toBeLessThan(0.1);
  expect(result.metrics.total).toBeLessThan(0.1);
});
