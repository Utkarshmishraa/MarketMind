// T-1227: the System and Backtest pages are containers (hook -> mapper -> components/ui). These are the mappers: words,
// groups and formatted numbers only, every state and figure from the server. Fixture bodies only (SIMULATED).
import {describe, expect, it} from 'vitest';
import {buildControls} from '../lib/session-controls';

const stamp = iso => `IST(${iso})`;

describe('React Query hands results to the page without a timer (T-1227 root cause)', () => {
  it('a frozen clock does not hold a finished read back from the page', async () => {
    const {vi} = await import('vitest');
    const {notifyManager} = await import('@tanstack/react-query');
    vi.useFakeTimers();   // like Playwright's clock.pauseAt: setTimeout(0) never fires
    try {
      await import('../components/QueryProvider.jsx');
      const seen = vi.fn();
      notifyManager.schedule(seen);
      await Promise.resolve();
      expect(seen).toHaveBeenCalledTimes(1);
    } finally { vi.useRealTimers(); }
  });
});
