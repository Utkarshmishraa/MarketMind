// The System tabs' one read, faked for component tests: `viewOf(parts)` is what useSystemView returns for a prepared
// answer whose parts are the given bodies (a part given as {failed: 'reason'} could not be read).
import {partOf} from '../../lib/system-view-part.js';

export function answerOf(parts) {
  return {schema: 'mm.system_view.v1', view: 'test', served_at: '2026-11-09T04:00:00Z', parts: Object.fromEntries(Object.entries(parts)
    .map(([name, body]) => [name, body && typeof body === 'object' && 'failed' in body && Object.keys(body).length === 1
      ? {status: 'UNAVAILABLE', reason: body.failed, built_at: null, age_s: null, body: null}
      : {status: 'AVAILABLE', reason: null, built_at: '2026-11-09T04:00:00Z', age_s: 1, body}]))};
}

/**
 * What the owner rule forbids on screen, found in rendered markup (the visible text and the tooltips): ticket numbers,
 * ALL_CAPS codes (FO_BAN_LIST, WARN, FAULT, STALE...) and file names. Returns the offending pieces (empty = clean).
 */
export function codesOnScreen(html) {
  const tips = [...String(html).matchAll(/\stitle="([^"]*)"/g)].map(m => m[1]);
  const text = [String(html).replace(/<[^>]+>/g, ' '), ...tips].join(' ').replace(/&#x27;|&quot;|&amp;/g, ' ');
  const found = [
    ...text.matchAll(/\bT-\d{2,}\b/g),
    ...text.matchAll(/\b[A-Z]{2,}_[A-Z_]{2,}\b/g),
    ...text.matchAll(/\b(?:WARN|FAULT|UNAVAILABLE|DEGRADED|STALE|INCIDENT|SUCCESS|FAILED|TIMEOUT|ENFORCED|ADVISORY)\b/g),
    ...text.matchAll(/\b[\w/-]+\.(?:py|ya?ml|jsx?|tsx?|md|conf|sqlite3?)\b/g),
  ];
  return [...new Set(found.map(m => m[0]))];
}

/** `held`: the newest read failed with `error` after a good answer (React Query keeps that answer as `data`). */
export function viewOf(parts, {pending = false, error = null, held = false} = {}) {
  const q = {data: pending || (error && !held) ? undefined : answerOf(parts), isPending: pending, isError: Boolean(error), error,
    refetch: async () => {}, status: pending ? 'pending' : error ? 'error' : 'success'};
  return {...q, part: name => partOf(q, name), rebuild: async () => q.data};
}
