'use client';
// 8 Oct 2026: the client's single shared test-mode state (lib/test-mode.js). Polls the Orchestrator's /test-mode once a
// minute; an error keeps the gate CLOSED (no status -> live data only), never the last "available".
import {useLiveQuery} from '@/lib/use-live-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {TEST_MODE_PATH, testGate} from '@/lib/test-mode';

export function useTestMode(ms = 60_000) {
  const read = useLiveQuery({key: ['orchestrator', TEST_MODE_PATH], url: `${orchestratorBaseUrl()}${TEST_MODE_PATH}`, intervalMs: ms});
  // This is a gate: a failed read must close it, even though the query retains the last body for other consumers.
  const status = read.error ? null : read.data;
  return {status, gate: testGate(status)};
}
