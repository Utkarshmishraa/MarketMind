// T-467 (T-403 MF6): the Development page's copied handoff names this repository, the active branch and the real
// freeze window, never the old D:\ path, "branch develop" or 09:00-15:35.
import { describe, expect, it, vi } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

vi.mock('@/lib/api-client', () => ({ getDevelopmentBoard: async () => ({ items: [] }) }));
const { HANDOFF_WHERE, HANDOFF_FREEZE } = await import('../components/DevelopmentBoard.jsx');

describe('Development handoff text', () => {
  it('names the C: repository, product-review-2026-10 and 08:15-15:45', () => {
    expect(HANDOFF_WHERE).toContain('C:\\DONOTDELETE\\MarketMind');
    expect(HANDOFF_WHERE).toContain('product-review-2026-10');
    expect(HANDOFF_FREEZE).toBe('08:15-15:45');
  });
  it('the component source has no stale path, branch or window', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'DevelopmentBoard.jsx'), 'utf8');
    expect(src).not.toMatch(/D:\\+Projects|branch develop|09:00-15:35/);
  });
});
