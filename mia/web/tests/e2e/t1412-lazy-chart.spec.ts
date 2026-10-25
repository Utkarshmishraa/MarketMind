import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import audit from '../../../../tests/e2e/cls-check.cjs';

test('T-1412 the stock pop-up loads its chart libraries on demand, not with the page that opens it', () => {
  // the pages that only open the pop-up (Trades > Holdings) must not ship recharts / lightweight-charts up front
  const manifest = JSON.parse(readFileSync(join(process.cwd(), '.next/react-loadable-manifest.json'), 'utf8'));
  const lazy = Object.keys(manifest).filter(name => name.includes('StockAnalysisModal'));
  for (const target of ['holdings/CandleChart', 'holdings/IndicatorChart'])
    expect(lazy.some(name => name.includes(target)), `${target} is a separate dynamic chunk of the pop-up`).toBe(true);
});

test('T-1877 the main Charts page loads the paired chart workspace as a separate chunk', () => {
  const manifest = JSON.parse(readFileSync(join(process.cwd(), '.next/react-loadable-manifest.json'), 'utf8'));
  const pairedChart = Object.keys(manifest).filter(name => name.includes('PairedChart'));
  expect(pairedChart.length, 'PairedChart is dynamically imported, not part of the first-paint route bundle').toBeGreaterThan(0);
});

test('T-1412 chart startup also stays within the CLS budget at 1920x1080', async ({page}) => {
  const result = await audit.audit(page, BASE_URL, '/chart', {width: 1920, height: 1080});
  expect(result.browserErrors).toEqual([]);
  expect(result.writes).toEqual([]);
  expect(result.metrics.cls, JSON.stringify(result.metrics.largestShifts)).toBeLessThan(0.1);
  expect(result.metrics.total).toBeLessThan(0.1);
});
