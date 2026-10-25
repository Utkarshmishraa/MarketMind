'use client';
// 8 Oct 2026: the client's single shared test-mode state; T-1607: its gate is desk-format.js testGate (the one gate). Polls the Orchestrator's /test-mode once a
// minute in session (a market poll: off-market it slows to lib/poll-cadence OFF_MARKET_POLL_MS); an error keeps the gate
// CLOSED (no status -> live data only), never the last "available".
import {useLiveQuery} from '@/lib/use-live-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {TEST_MODE_PATH} from '@/lib/test-mode';
import {getJson} from '@/lib/get-json';
import fmtCore from '../lib/desk-logic/fmt-core.js';   // T-1724: the gate only, not the Desk formatting file

/** The test-mode read (useLiveQuery options). */
export const testModeRead = (ms = 60_000) => ({key: ['orchestrator', TEST_MODE_PATH], url: `${orchestratorBaseUrl()}${TEST_MODE_PATH}`,
  intervalMs: ms, market: true});

/** Re-read /test-mode now, bypassing the shared tab cache (getJson maxAgeMs 0): off-market the poll is 15 min, so a
 * toggle in this browser must not act on an answer that old. Writes the one shared query, so every reader updates; a
 * failure lands in that query's error state, which closes the gate (the returned promise only avoids an unhandled reject). */
export function refreshTestMode(client) {
  const read = testModeRead();
  return client.fetchQuery({queryKey: read.key, queryFn: () => getJson(read.url), staleTime: 0}).catch(() => null);
}

export function useTestMode(ms = 60_000) {
  const read = useLiveQuery(testModeRead(ms));
  // This is a gate: a failed read must close it, even though the query retains the last body for other consumers.
  const status = read.error ? null : read.data;
  return {status, gate: fmtCore.testGate(status)};
}
