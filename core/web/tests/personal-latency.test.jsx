// Live 8 Oct 2026 ("UI is showing me data late for my trades"): the personal panels polled the Tracker every 15 s
// (Personal trades v1/v2), 60 s (Live chart rail, Orchestrator desk charts) and v1 never re-read closed trades after
// mount. These tests pin the faster, visibility-paused cadence and the honest "Kite read" age.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { PERSONAL_POLL_ACTIVE_MS, PERSONAL_POLL_IDLE_MS, personalPollMs } from '../lib/personal-poll';
import { datasetQuery } from '../hooks/query-core';
import { publishShellSession } from '../lib/shell-session';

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
  it('the Charts menu reads the Tracker every 15 s in session (was 60 s): the same positions dataset as Trades', () => {
    expect(src('components/chart/ChartsPage.jsx')).toMatch(/useDataset\('personalPositions'\)/);
    publishShellSession({ mode: 'LIVE' });
    try { expect(datasetQuery('personalPositions').refetchInterval({ state: { data: { items: [] } } })).toBe(15000); }
    finally { publishShellSession(null); }
  });
});


