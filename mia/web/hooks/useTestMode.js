'use client';
// 8 Oct 2026: the client's single shared test-mode state (lib/test-mode.js). Polls the Orchestrator's /test-mode once a
// minute; an error keeps the gate CLOSED (no status -> live data only), never the last "available".
import {useEffect, useState} from 'react';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {TEST_MODE_PATH, testGate} from '@/lib/test-mode';

export function useTestMode(ms = 60_000) {
  const [status, setStatus] = useState(null);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const r = await fetch(`${orchestratorBaseUrl()}${TEST_MODE_PATH}`, {cache: 'no-store'});
        const body = r.ok ? await r.json() : null;
        if (alive) setStatus(body);
      } catch { if (alive) setStatus(null); }
    };
    load();
    const id = setInterval(load, ms);
    return () => { alive = false; clearInterval(id); };
  }, [ms]);
  return {status, gate: testGate(status)};
}
