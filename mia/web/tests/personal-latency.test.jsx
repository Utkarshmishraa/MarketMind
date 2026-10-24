// Live 8 Oct 2026 ("UI is showing me data late for my trades"): the personal panels polled the Tracker every 15 s
// (Personal trades v1/v2), 60 s (Live chart rail, Orchestrator desk charts) and v1 never re-read closed trades after
// mount. These tests pin the faster, visibility-paused cadence and the honest "Kite read" age.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { PERSONAL_POLL_ACTIVE_MS, PERSONAL_POLL_IDLE_MS, PERSONAL_TRADES_SESSION_POLL_MS, personalPollMs } from '../lib/personal-poll';
import { personalTradesQuery } from '../hooks/usePersonalTrades';
import { datasetQuery } from '../hooks/query-core';
import { publishShellSession } from '../lib/shell-session';
import { stripFigures } from '../components/personal/model.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = rel => readFileSync(path.join(here, '..', rel), 'utf8');

describe('personal poll cadence', () => {
  // time-awareness G10 #1: the phase is the shell's session/mode answer (one source), never the Tracker's sync flag
  const OPEN_POS = { items: [{ id: 'a', status: 'OPEN', quantity: 65 }], sync: { market: 'OPEN' } };
  it('is 15 s in session and off-market (before the off-market floor); phase unknown: 5 s only while a position is open', () => {
    expect(PERSONAL_POLL_ACTIVE_MS).toBe(5000);
    expect(PERSONAL_POLL_IDLE_MS).toBe(15000);
    expect(personalPollMs({ items: [] }, { mode: 'LIVE' })).toBe(15000);
    expect(personalPollMs(OPEN_POS, { mode: 'LIVE' })).toBe(15000);   // G10 decision: same load as before; prices stay 1 s
    expect(personalPollMs(OPEN_POS, { mode: 'CLOSED' })).toBe(15000);   // old code: 5 s all night with a carried position
    expect(personalPollMs(OPEN_POS, null)).toBe(5000);
    expect(personalPollMs({ items: [{ id: 'a', status: 'CLOSED', quantity: 65 }], sync: { market: 'OPEN' } }, null)).toBe(15000);
    expect(personalPollMs(null, null)).toBe(15000);
  });
  it('the Live chart rail reads the Tracker every 15 s in session (was 60 s): the same positions dataset as Trades', () => {
    expect(src('components/chart/LiveChart.jsx')).toMatch(/useDataset\('personalPositions'\)/);
    publishShellSession({ mode: 'LIVE' });
    try { expect(datasetQuery('personalPositions').refetchInterval({ state: { data: { items: [] } } })).toBe(15000); }
    finally { publishShellSession(null); }
  });
  it('polls closed trades every 30 s only in session; every poll pauses hidden tabs and refreshes on return (T-1227 React Query)', () => {
    const range = { from: '2026-10-01', to: '2026-10-08' };
    expect(PERSONAL_TRADES_SESSION_POLL_MS).toBe(30_000);
    const inSession = personalTradesQuery(range, true);
    expect(inSession.refetchInterval).toBe(30_000);
    expect(inSession.refetchOnWindowFocus).toBe(true);
    const closed = personalTradesQuery(range, false);
    expect(closed.refetchInterval).toBe(false);
    expect(closed.refetchOnWindowFocus).toBe(false);
    for (const q of [inSession, datasetQuery('personalPositions'), datasetQuery('personalPrices')]) expect(q.refetchIntervalInBackground).toBe(false);
  });
  it('Trades v2 uses the shared cadence (the desk charts: orchestrator/tests/test_personal_latency_desk.py)', () => {
    const q = datasetQuery('personalPositions');
    publishShellSession({ mode: 'LIVE' });   // the shell's session/mode answer: in session
    try {
      expect(q.refetchInterval({ state: { data: { items: [] } } })).toBe(PERSONAL_POLL_IDLE_MS);
      expect(datasetQuery('personalPrices').refetchInterval({ state: {} })).toBe(1000);
    } finally { publishShellSession(null); }
    expect(q.refetchInterval({ state: { data: undefined } })).toBe(PERSONAL_POLL_IDLE_MS);   // phase unknown, no position
    expect(src('components/personal/PersonalTrades.jsx')).not.toMatch(/usePoll|setInterval|backendFetch|fetch\(/);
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
