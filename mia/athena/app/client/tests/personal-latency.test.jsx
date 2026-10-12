// Live 8 Oct 2026 ("UI is showing me data late for my trades"): the personal panels polled the Tracker every 15 s
// (Personal trades v1/v2), 60 s (Live chart rail, Orchestrator desk charts) and v1 never re-read closed trades after
// mount. These tests pin the faster, visibility-paused cadence and the honest "Kite read" age.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { PERSONAL_POLL_ACTIVE_MS, PERSONAL_POLL_IDLE_MS, PERSONAL_TRADES_SESSION_POLL_MS, kiteReadAge, personalPollMs, startClosedTradesPolling } from '../lib/personal-trades';
import { openSetKey } from '../components/personal/PersonalTrades.jsx';
import { POSITIONS_POLL_MS } from '../components/chart-v2/ChartV2.jsx';
import { stripFigures } from '../components/personal-v2/model.js';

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
  it('v1 and v2 use the shared cadence (the desk charts: orchestrator/tests/test_personal_latency_desk.py)', () => {
    expect(src('components/personal/PersonalTrades.jsx')).not.toMatch(/REFRESH_MS = 15000/);
    expect(src('components/personal/PersonalTrades.jsx')).toMatch(/setInterval\(tick, pollMs\)/);
    expect(src('components/personal-v2/PersonalTradesV2.jsx')).toMatch(/usePoll\(useCallback\(\(\) => loadPositionsAll\(\), \[\]\), pollMs(?:,|\))/);
    expect(src('components/personal-v2/PersonalTradesV2.jsx')).toMatch(/startClosedTradesPolling\(loadTrades, positions\.data\?\.sync\?\.market === 'OPEN'\)/);
  });
});

describe('closed trades follow the open set (v1)', () => {
  it('the key changes when a leg opens, adds, closes or its P&L arrives', () => {
    const open = { items: [{ id: 'a', quantity: 65 }], day: { trades: 3, realised: 100 } };
    const added = { items: [{ id: 'a', quantity: 130 }], day: { trades: 3, realised: 100 } };
    const closed = { items: [], day: { trades: 4, realised: null } };
    const repaired = { items: [], day: { trades: 4, realised: -250 } };
    const keys = [open, added, closed, repaired].map(openSetKey);
    expect(new Set(keys).size).toBe(4);
    expect(openSetKey({ ...open })).toBe(keys[0]);
  });
});

describe('honest data age', () => {
  const now = Date.parse('2026-10-08T08:42:45Z');
  it('is the last successful Kite read, not the time this page asked', () => {
    expect(kiteReadAge({ last_sync_at: '2026-10-08T08:42:44Z', last_ok_sync_at: '2026-10-08T08:42:30Z', last_sync_status: 'DEGRADED' }, now))
      .toEqual({ at: '2026-10-08T08:42:30Z', seconds: 15, degraded: true });
    expect(kiteReadAge({ last_sync_at: '2026-10-08T08:42:42Z', last_sync_status: 'OK' }, now).seconds).toBe(3);
    expect(kiteReadAge({ last_sync_at: '2026-10-08T08:42:42Z', last_sync_status: 'DEGRADED' }, now)).toBeNull();
    expect(kiteReadAge(null, now)).toBeNull();
  });
  it('v1 shows the Kite read age, v2 strip ages from the last successful read', () => {
    expect(src('components/personal/PersonalTrades.jsx')).toMatch(/Kite read \$\{fmtTime\(age\.at\)\} IST \(\$\{age\.seconds\} s ago\)/);
    const strip = stripFigures({ sync: { last_sync_at: '2026-10-08T08:42:44Z', last_ok_sync_at: '2026-10-08T08:42:30Z' }, now, staleSeconds: 10 });
    expect(strip.lastSync).toBe('2026-10-08T08:42:30Z');
    expect(strip.stale).toBe(true);
  });
});

describe('personal v2 strip: age only from a successful Kite read (review of 789f482)', () => {
  it('shows no age when the Tracker has had no successful read since a restart', async () => {
    const { stripFigures } = await import('../components/personal-v2/model.js');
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
