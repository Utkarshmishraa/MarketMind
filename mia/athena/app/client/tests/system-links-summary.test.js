import { describe, expect, it } from 'vitest';
import { reachableSummary } from '../components/SystemLinks.jsx';

// 15 Oct: Docker showed "1/20 reachable"; services the stack does not run must not count as down.
describe('reachableSummary', () => {
  it('counts only deployed services', () => {
    const items = [{ status: 'UP' }, { status: 'UP' }, { status: 'DOWN' }, { status: 'NOT_DEPLOYED' }];
    expect(reachableSummary(items)).toBe('2/3 reachable');
  });
  it('handles no data', () => {
    expect(reachableSummary(null)).toBe('0/0 reachable');
  });
});
