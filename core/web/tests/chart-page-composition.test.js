import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const page = readFileSync(join(__dirname, '..', 'app', 'charts', 'page.jsx'), 'utf8');

describe('Charts route composition boundary', () => {
  it('renders the Charts page and owns no page behaviour', () => {
    expect(page.split(/\r?\n/).length).toBeLessThanOrEqual(15);
    expect(page).toContain("@/components/chart/ChartsPage");
    expect(page).not.toMatch(/ChartSwitch|LiveChart/);
    expect(page).not.toMatch(/\b(?:useState|useEffect|useCallback|fetch)\s*\(/);
  });
});
