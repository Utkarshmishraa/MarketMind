// T-1275: the post-deploy smoke's one harmless write. T-1273 shipped because the smoke only read pages: every browser
// write answered the web write proxy's own 404 {"detail":"Not found"} and nothing noticed. This makes one write along
// the browser's path (POST /mia-backend/orchestrator/... -> middleware.js -> /api/service-write -> decisions, with the
// service token attached server-side) that can change nothing: the alert-ack route with a JSON array as its body.
// Decisions' token guard answers 401 before any route code when the token is missing; with the token, FastAPI rejects
// the array at body validation with 422 (detail = a list of errors) before the handler runs. So 422 proves the proxy
// reached decisions AND the token was accepted, and no acknowledgement can be written. Every other answer fails.
const PROBE_PATH = '/mia-backend/orchestrator/api/orchestrator/alerts/ack';
const PROBE_BODY = '[]';

function classifyWriteProbe(status, body) {
  const detail = body && typeof body === 'object' ? body.detail : undefined;
  if (status === 422 && Array.isArray(detail)) return {ok: true, reason: 'write reached decisions through the proxy with the service token (422 body validation; nothing written)'};
  if (status === 404) return {ok: false, reason: detail === 'Not found' ? 'write proxy answered its own 404 "Not found": browser writes do not reach the backend (T-1273)' : `404 ${String(detail || '').slice(0, 120)}`};
  if (status === 401) return {ok: false, reason: 'decisions refused the write (401): the proxy did not attach the service token'};
  if (status === 403) return {ok: false, reason: `the write was refused by a host/origin guard (403 ${String(detail || '').slice(0, 120)})`};
  if (status === 502 || status === 503 || status === 504) return {ok: false, reason: `the write proxy could not reach decisions (${status})`};
  if (status >= 200 && status < 300) return {ok: false, reason: `the probe write was ACCEPTED (${status}); it must be refused at validation and change nothing`};
  return {ok: false, reason: `unexpected answer ${status}${detail ? ` ${JSON.stringify(detail).slice(0, 120)}` : ''}`};
}

async function writeProbe(base, fetchFn = fetch) {
  const url = base.replace(/\/$/, '') + PROBE_PATH;
  let status;
  let body = null;
  try {
    const r = await fetchFn(url, {
      method: 'POST', body: PROBE_BODY, redirect: 'manual', signal: AbortSignal.timeout(15000),
      headers: {'Content-Type': 'application/json', Origin: new URL(base).origin, 'Sec-Fetch-Site': 'same-origin'},
    });
    status = r.status;
    try { body = JSON.parse(await r.text()); } catch { body = null; }
  } catch (e) {
    return {ok: false, status: null, reason: `write probe: ${String(e.message || e).split('\n')[0].slice(0, 160)}`};
  }
  return {status, ...classifyWriteProbe(status, body)};
}

module.exports = {PROBE_PATH, PROBE_BODY, classifyWriteProbe, writeProbe};
