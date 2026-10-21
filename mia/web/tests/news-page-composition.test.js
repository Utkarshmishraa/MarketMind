import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const page = readFileSync(join(__dirname, '..', 'app', 'ai', 'news', 'page.jsx'), 'utf8');

describe('Market News route composition boundary (T-1223: under /ai/news)', () => {
  it('delegates the feature view without owning data or presentation behavior', () => {
    expect(page.split(/\r?\n/).length).toBeLessThanOrEqual(8);
    expect(page).toContain("@/components/ai/news/NewsBoard");
    expect(page).not.toMatch(/\b(?:useState|useEffect|useCallback|fetch)\s*\(/);
  });
});
