import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const page = readFileSync(join(__dirname, '..', 'app', 'chart', 'page.jsx'), 'utf8');

describe('Live Chart route composition boundary', () => {
  it('composes the chart switch and feature view without owning page behavior', () => {
    expect(page.split(/\r?\n/).length).toBeLessThanOrEqual(15);
    expect(page).toContain("@/components/chart/LiveChartV1");
    expect(page).toContain("@/components/chart-v2/ChartSwitch");
    expect(page).not.toMatch(/\b(?:useState|useEffect|useCallback|fetch)\s*\(/);
  });
});
