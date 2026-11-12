import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const page = readFileSync(join(__dirname, '..', 'app', 'news', 'page.jsx'), 'utf8');

describe('Market News route composition boundary (T-1403: /news; T-2448: no Knowledge tab)', () => {
  it('delegates the feature view without owning data or presentation behavior', () => {
    expect(page.split(/\r?\n/).length).toBeLessThanOrEqual(16);   // + generateMetadata (T-1011 first title names the tab)
    expect(page).toContain("@/components/ai/news/NewsBoard");
    expect(page).toContain("redirect('/ai')");   // T-2448: the Knowledge tab redirects to the AI library figures (T-3409: the AI page)
    expect(page).not.toMatch(/\b(?:useState|useEffect|useCallback|fetch)\s*\(/);
  });
});
