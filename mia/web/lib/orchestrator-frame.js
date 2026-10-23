// T-469 (T-389 should-fix, desk review 7 Oct #10): the embedded Orchestrator never shows as a blank frame. A same-origin
// health probe (through the /mia-backend/orchestrator proxy) decides; a failed probe names the time it first failed.
export const ORCH_HEALTH_PATH = '/mia-backend/orchestrator/health';
export const PROBE_MS = 30000;

export function istClock(date) {
  return formatIstClock(date);
}

export function unreachableText(since) {
  return `Orchestrator unreachable since ${istClock(since)} IST · positions UNKNOWN`;
}

/** One probe: true when the Orchestrator answered /health with 2xx in time, false otherwise (never throws). The read is
 * the browser's one (lib/get-json: an answer another tab got within 80 % of PROBE_MS is reused). */
export async function probeOrchestrator(read = (url) => getJson(url, {maxAgeMs: PROBE_MS * 0.8, timeoutMs: 8000})) {
  try {
    await read(ORCH_HEALTH_PATH);
    return true;
  } catch {
    return false;
  }
}
import {istClock as formatIstClock} from '@/lib/ist-format';
import {getJson} from '@/lib/get-json';
