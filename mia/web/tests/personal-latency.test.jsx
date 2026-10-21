// Live 8 Oct 2026 ("UI is showing me data late for my trades"): the personal panels polled the Tracker every 15 s
// (Personal trades v1/v2), 60 s (Live chart rail, Orchestrator desk charts) and v1 never re-read closed trades after
// mount. These tests pin the faster, visibility-paused cadence and the honest "Kite read" age.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { PERSONAL_POLL_ACTIVE_MS, PERSONAL_POLL_IDLE_MS, PERSONAL_TRADES_SESSION_POLL_MS, personalPollMs, startClosedTradesPolling } from '../lib/personal-trades';
import { POSITIONS_POLL_MS } from '../components/chart/LiveChart.jsx';
import { stripFigures } from '../components/personal/model.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = rel => readFileSync(path.join(here, '..', rel), 'utf8');

describe('personal poll cadence', () => {
  it('is 5 s while a position is open or the session is open, 15 s otherwise', () => {
    expect(PERSONAL_POLL_ACTIVE_MS).toBe(5000);
    expect(PERSONAL_POLL_IDLE_MS).toBe(15000);
    expect(personalPollMs({ items: [{ id: 'a', status: 'OPEN', quantity: 65 }], sync: { market: 'OUTSIDE_SESSION_HOURS' } })).toBe(5000);
    expect(personalPollMs({ items: [], sync: { market: 'OPEN' } })).toBe(5000);
    expect(personalPollMs({ items: [{ id: 'a', status: 'CLOSED', quantity: 65 }], sync: { market: 'OUTSIDE_SESSION_HOURS' } })).toBe(15000);
    expect(personalPollMs(null)).toBe(15000);
  });
  it('the Live chart rail reads the Tracker every 5 s (was 60 s)', () => {
    expect(POSITIONS_POLL_MS).toBe(5000);
  });
  it('polls closed trades every 30 s only in session, pauses hidden tabs and refreshes on return', () => {
    vi.useFakeTimers();
    try {
      let onVisibility;
      const visibility = {hidden: false, addEventListener: vi.fn((name, fn) => { if (name === 'visibilitychange') onVisibility = fn; }),
        removeEventListener: vi.fn()};
      const load = vi.fn();
      const stop = startClosedTradesPolling(load, true, visibility);
      expect(PERSONAL_TRADES_SESSION_POLL_MS).toBe(30_000);
      vi.advanceTimersByTime(29_999);
      expect(load).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      expect(load).toHaveBeenCalledTimes(1);
      visibility.hidden = true;
      vi.advanceTimersByTime(30_000);
      expect(load).toHaveBeenCalledTimes(1);
      visibility.hidden = false;
      onVisibility();
      expect(load).toHaveBeenCalledTimes(2);
      stop();
      vi.advanceTimersByTime(30_000);
      expect(load).toHaveBeenCalledTimes(2);

      const closedLoad = vi.fn();
      const stopClosed = startClosedTradesPolling(closedLoad, false, visibility);
      vi.advanceTimersByTime(60_000);
      expect(closedLoad).not.toHaveBeenCalled();
      stopClosed();
    } finally { vi.useRealTimers(); }
  });
  it('Trades v2 uses the shared cadence (the desk charts: orchestrator/tests/test_personal_latency_desk.py)', () => {
    expect(src('components/personal/PersonalTrades.jsx')).toMatch(/usePoll\(useCallback\(\(\) => loadPositionsAll\(\), \[\]\), pollMs(?:,|\))/);
    expect(src('components/personal/PersonalTrades.jsx')).toMatch(/startClosedTradesPolling\(loadTrades, positions\.data\?\.sync\?\.market === 'OPEN'\)/);
  });
});

describe('honest data age', () => {
  const now = Date.parse('2026-10-08T08:42:45Z');
  it('the v2 strip ages from the last successful Kite read, not the time this page asked', () => {
    const strip = stripFigures({ sync: { last_sync_at: '2026-10-08T08:42:44Z', last_ok_sync_at: '2026-10-08T08:42:30Z' }, now, staleSeconds: 10 });
    expect(strip.lastSync).toBe('2026-10-08T08:42:30Z');
    expect(strip.stale).toBe(true);
  });
});

describe('personal v2 strip: age only from a successful Kite read (review of 789f482)', () => {
  it('shows no age when the Tracker has had no successful read since a restart', async () => {
    const { stripFigures } = await import('../components/personal/model.js');
    const now = Date.parse('2026-10-08T09:00:10Z');
    const failedOnly = stripFigures({ sync: { last_sync_at: '2026-10-08T09:00:05Z', last_ok_sync_at: null }, now });
    expect(failedOnly.lastSync).toBe(null);
    expect(failedOnly.age).toBe(null);
    const ok = stripFigures({ sync: { last_sync_at: '2026-10-08T09:00:05Z', last_ok_sync_at: '2026-10-08T09:00:00Z' }, now });
    expect(ok.age).toBe(10);
    const older = stripFigures({ sync: { last_sync_at: '2026-10-08T09:00:05Z' }, now });
    expect(older.age).toBe(5);
  });
});
