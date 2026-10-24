'use client';
// 8 Oct 2026: the client's single shared test-mode state; T-1607: its gate is desk-format.js testGate (the one gate). Polls the Orchestrator's /test-mode once a
// minute in session (a market poll: off-market it slows to lib/poll-cadence OFF_MARKET_POLL_MS); an error keeps the gate
// CLOSED (no status -> live data only), never the last "available".
import {useLiveQuery} from '@/lib/use-live-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {TEST_MODE_PATH} from '@/lib/test-mode';
import fmtCore from '../lib/desk-logic/fmt-core.js';   // T-1724: the gate only, not the Desk formatting file

/** The test-mode read (useLiveQuery options). */
export const testModeRead = (ms = 60_000) => ({key: ['orchestrator', TEST_MODE_PATH], url: `${orchestratorBaseUrl()}${TEST_MODE_PATH}`,
  intervalMs: ms, market: true});

export function useTestMode(ms = 60_000) {
  const read = useLiveQuery(testModeRead(ms));
  // This is a gate: a failed read must close it, even though the query retains the last body for other consumers.
  const status = read.error ? null : read.data;
  return {status, gate: fmtCore.testGate(status)};
}
