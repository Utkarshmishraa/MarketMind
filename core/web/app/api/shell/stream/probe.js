// T-1141 / T-2523: the one reader of the signal engine's /health for GET /api/shell/stream (read-only, nothing secret).
// T-2523 (measured 31 Oct in the local copy's web container): while the feed project is stopped the name `collector` is
// unknown to Docker's DNS, which forwards it upstream; Node's getaddrinfo lookup (what fetch uses) then hangs ~4 s and
// holds one of the libuv thread pool's 4 threads the whole time (the 3 s abort does not free it), so a few polls queue
// every other lookup and file read of the web server (5 lookups at once: the last ended after 12 s). Now:
//   1. the name is looked up first with c-ares (dns.Resolver: its own sockets, never the thread pool), 1 s at most; a
//      name that does not answer is "signal engine not running" at once, and fetch's getaddrinfo is never started;
//   2. one probe at a time (single flight) and its answer is kept briefly (STREAM_MEMO_MS), so many tabs or polls cost
//      one probe.
// The browser does not read this at all while the board's header.data says capture RESTING (MarketPanel DataWhy).
import {promises as dns} from 'node:dns';
import {isIP} from 'node:net';
import {serverBackend} from '@/lib/front-door.cjs';

export const STREAM_MEMO_MS = 10_000;     // under the details' 15 s poll: each poll still gets a new answer
export const NAME_LOOKUP_MS = 1_000;      // Docker's DNS answers a running service's name in ~1 ms
export const HEALTH_TIMEOUT_MS = 3_000;

const resolveName = host => new dns.Resolver({timeout: NAME_LOOKUP_MS, tries: 1}).resolve4(host);

/** Does the backend's host name answer? An IP or localhost needs no lookup. */
async function nameAnswers(host, resolve4) {
  if (host === 'localhost' || isIP(host)) return true;
  try {
    await resolve4(host);
    return true;
  } catch {
    return false;
  }
}

async function probe(resolve4) {
  const base = serverBackend('collector');
  const host = new URL(base).hostname;
  if (!(await nameAnswers(host, resolve4))) {
    return {state: 'unreadable', reason: `signal engine not running (the name ${host} does not resolve)`};
  }
  try {
    const res = await fetch(`${base}/health`, {cache: 'no-store', signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS)});
    // T-2123: /health answers 503 when capture is expected and off (the ticker down in session, e.g. before the Kite
    // login); that body still carries the WebSocket state, so it is a state to show, not an unreadable engine
    const raw = res.ok || res.status === 503 ? await res.json().catch(() => null) : null;
    const h = raw && (res.ok || raw.capture) ? raw : null;
    if (!h) return {state: 'unreadable', reason: `signal engine HTTP ${res.status}`};
    const ws = h.ws || {};
    return {
      state: ws.state || 'unknown', connected: ws.state === 'connected', connections: ws.connections ?? null,
      subscribed: h.symbols?.subscribed ?? null, ticking: h.symbols?.ticking ?? null,
      lastTickAgeS: Number.isFinite(h.last_tick_age_s) ? Math.round(h.last_tick_age_s) : null, engine: h.status || null,
      // T-2669: why the engine is not READY (2 Nov it said DEGRADED all afternoon and nobody could see why)
      engineReason: h.status && h.status !== 'READY' ? String(h.reason || '') || null : null,
    };
  } catch (error) {
    return {state: 'unreadable', reason: error?.name === 'TimeoutError' ? 'signal engine did not answer in 3 s' : 'signal engine unreachable'};
  }
}

/** One reader with its own kept answer: `read()` answers the kept body while it is young, else joins the running probe
 *  or starts one. `resolve4` and `now` are the name lookup and the clock (tests pass fakes). */
export function streamReader({resolve4 = resolveName, now = Date.now} = {}) {
  let kept = null, flight = null;
  return function read() {
    if (kept && now() - kept.at < STREAM_MEMO_MS) return Promise.resolve(kept.body);
    if (!flight) {
      flight = probe(resolve4).then((body) => { kept = {body, at: now()}; return body; }).finally(() => { flight = null; });
    }
    return flight;
  };
}
