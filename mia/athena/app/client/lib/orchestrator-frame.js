// T-469 (T-389 should-fix, desk review 7 Oct #10): the embedded Orchestrator never shows as a blank frame. A same-origin
// health probe (through the /mia-backend/orchestrator proxy) decides; a failed probe names the time it first failed.
export const ORCH_HEALTH_PATH = '/mia-backend/orchestrator/health';
export const PROBE_MS = 30000;

export function istClock(date) {
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false })
    .format(date);
}

export function unreachableText(since) {
  return `Orchestrator unreachable since ${istClock(since)} IST · positions UNKNOWN`;
}

/** One probe: true when the Orchestrator answered /health with 2xx in time, false otherwise (never throws). */
export async function probeOrchestrator(fetchImpl = globalThis.fetch, timeoutMs = 8000) {
  try {
    const res = await fetchImpl(ORCH_HEALTH_PATH, { cache: 'no-store', signal: AbortSignal.timeout(timeoutMs) });
    return Boolean(res && res.ok);
  } catch {
    return false;
  }
}
