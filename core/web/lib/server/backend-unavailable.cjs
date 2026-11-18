// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// T-1627 (22 Oct 12:18:44, live: a read through the front door answered 500 while the decisions service restarted): the
// ONE "backend not answering" answer of the web server. When a service cannot be reached (connection refused, reset,
// timed out: it is restarting or down), the front door answers 503 Service Unavailable with a Retry-After header and a
// plain `detail` that names the service, so every page's read error (lib/get-json readError shows `detail`) says
// "restarting, retrying" instead of a bare 500 / "Internal Server Error". Used by
//   - the route handlers (app/api/*, lib/server/*): backendUnavailable(service) is their answer when fetch() throws;
//   - the proxied paths (next.config.js rewrites of /api/<service>/*): Next's rewrite proxy answers every proxy error with
//     a hard-coded 500 (next/dist/server/lib/router-utils/proxy-request.js), so installProxyUnavailable() turns that
//     answer into this one for a connection error. Pinned by tests/t1627-backend-unavailable.test.js, which drives Next's
//     own proxyRequest against a closed port (a Next upgrade that changes the proxy fails that test, not production).
// CommonJS so next.config.js can require it. Read-only: it only shapes an error answer.
const {SERVICES, proxyTarget} = require('../front-door.cjs');

/** Seconds a client should wait before it reads again (a container restart takes a few seconds; pages poll anyway). */
const RETRY_AFTER_S = 5;
// errors that mean "nobody answered" (the service is restarting or down), as opposed to a bad answer
const UNREACHABLE = new Set(['ECONNREFUSED', 'ECONNRESET', 'ETIMEDOUT', 'EHOSTUNREACH', 'ENOTFOUND', 'EAI_AGAIN', 'EPIPE',
  'UND_ERR_CONNECT_TIMEOUT', 'UND_ERR_SOCKET']);
// Review 24 Oct: for a WRITE only these mean "the connection was never made, so the request was never sent". A timeout or
// a reset can come after the service received the POST (an approval or an ack may have been applied), so a write that
// failed that way has an unknown outcome and must not be answered "not reached" or invite a blind retry.
const NEVER_CONNECTED = new Set(['ECONNREFUSED', 'ENOTFOUND', 'EAI_AGAIN', 'EHOSTUNREACH', 'UND_ERR_CONNECT_TIMEOUT']);

/** The service's name as the stack and the System page call it (compose name: broker, ideas, trades, ...). */
function serviceLabel(service) {
  return (SERVICES[service] && SERVICES[service].compose) || 'MarketMind';
}

/** The service a front-door path goes to (an /api/<service> prefix), else null. */
function serviceOfPath(url) {
  const target = proxyTarget(String(url || '').split('?')[0]);
  return target ? target[0] : null;
}

/** "The ideas service": how an answer names the service. */
function serviceName(service) {
  return `${serviceLabel(service)} service`;
}

function unavailableBody(service) {
  return {
    detail: `The ${serviceName(service)} is not answering (it may be restarting). Retrying in ${RETRY_AFTER_S} s.`,
    status: 'UNAVAILABLE', service: serviceLabel(service), retry_after_s: RETRY_AFTER_S,
  };
}

// No Cache-Control on these error answers (24 Oct, gate 79067a76): 502, 503 and 504 are not cacheable by default and
// carry no freshness, so no cache stores them (RFC 9111 sections 3 and 4.2.2) and `no-store` adds nothing, but with it
// Chrome no longer drains a response body the page never reads: the framed Desk's GET /coach-content.json (coach.js,
// dashboard.js: `r.ok ? r.json() : null`) then stayed "in flight" forever while decisions was down, so the page never
// reached network idle (Next's old proxy 500 had no Cache-Control and finished). Pinned by
// tests/e2e/t1627-unread-error-body.spec.ts.
const answerHeaders = () => ({'Content-Type': 'application/json'});
const unavailableHeaders = () => ({'Retry-After': String(RETRY_AFTER_S), ...answerHeaders()});

/** A route handler's answer when its backend did not answer: 503 + Retry-After. `extra` adds fields (e.g. provider). */
function backendUnavailable(service, extra = {}) {
  return new Response(JSON.stringify({...unavailableBody(service), ...extra}), {status: 503, headers: unavailableHeaders()});
}

const errorCode = (error) => error && (error.code || (error.cause && error.cause.code));
const isTimeout = (error) => Boolean(error) && (error.name === 'TimeoutError' || error.name === 'AbortError'
  || errorCode(error) === 'ETIMEDOUT');

/** True for a fetch / socket error that means the service did not answer (also a fetch() TypeError wrapping one). */
function isUnreachable(error) {
  if (!error) return false;
  return UNREACHABLE.has(errorCode(error)) || isTimeout(error);
}

/** True when the connection was never made (refused, unknown host): a request that fails so was never sent. */
function neverConnected(error) {
  return NEVER_CONNECTED.has(errorCode(error));
}

/**
 * A proxied WRITE's answer when forwarding it threw. Never connected: 503 + Retry-After, the change was not sent and
 * trying again is safe. Anything else (timeout, reset, an unknown error after the request left): the outcome is unknown,
 * 504 (timeout) or 502, no Retry-After, and the text says to check the item before trying again (nothing retries a write).
 */
function writeFailed(service, error) {
  const base = {service: serviceLabel(service)};
  if (neverConnected(error)) {
    return new Response(JSON.stringify({...base, status: 'NOT_SENT', retry_after_s: RETRY_AFTER_S,
      detail: `The ${serviceName(service)} is not answering (it may be restarting). Your change was not sent; you can try again in a few seconds.`}),
    {status: 503, headers: unavailableHeaders()});
  }
  const timedOut = isTimeout(error);
  const why = timedOut ? 'did not answer in time' : 'dropped the connection before answering';
  return new Response(JSON.stringify({...base, status: 'OUTCOME_UNKNOWN',
    detail: `The ${serviceName(service)} ${why}. Your change may or may not have been applied: check the item before trying again.`}),
  {status: timedOut ? 504 : 502, headers: answerHeaders()});
}

// T-3599 (owner log 14 Nov 2026 14:59, 15:00, 15:18: each ideas start): Next's rewrite proxy logs every refused call
// twice as a ten-line error object (proxy-request.js `console.error('Failed to proxy <target>', err)`, then the router's
// `console.error(err)` of the same rejection). A connection error is now ONE plain line per call, counted per peer
// for the outage (a gap of OUTAGE_GAP_MS without a refused call starts a new count); both Next lines are dropped for
// that error only (marked), every other console.error is untouched. The path is logged without its query.
const OUTAGE_GAP_MS = 60 * 1000;
const PROXY_LOGGED = Symbol.for('marketmind.proxyUnavailableLogged');
const outages = new Map();   // peer -> {count, since, last}

function peerOf(target, err) {
  try {
    const url = new URL(String(target && (target.href || target)));
    if (url.host) return url.host;
  } catch { /* fall back to the socket error's address */ }
  return err && err.address ? `${err.address}:${err.port}` : 'unknown';
}

/** The one plain line for a proxied call that reached nobody; `now` (ms) and `log` are injectable for tests. */
function proxyUnavailableLine(err, req, target, {now = Date.now(), log = (line) => console.warn(line)} = {}) {
  const peer = peerOf(target, err);
  const prev = outages.get(peer);
  const run = prev && now - prev.last <= OUTAGE_GAP_MS ? prev : {count: 0, since: now};
  run.count += 1;
  run.last = now;
  outages.set(peer, run);
  const route = String((req && req.url) || '').split('?')[0];
  const why = errorCode(err) === 'ECONNREFUSED' ? 'starting' : 'not answering';
  const line = `web proxy: ${serviceLabel(serviceOfPath(route))} ${why} (${errorCode(err) || err.name}) `
    + `${(req && req.method) || 'GET'} ${route} -> ${peer}; refused call ${run.count} since `
    + `${new Date(run.since).toISOString()}`;
  log(line);
  return line;
}

/** Drops console.error calls that carry an error proxyUnavailableLine already logged (Next's two lines). Idempotent. */
function installProxyLogFilter(target = console) {
  if (target.error && target.error.__mmProxyFilter) return false;
  const error = target.error;
  const filtered = function proxyFilteredError(...args) {
    if (args.some((a) => a && typeof a === 'object' && a[PROXY_LOGGED])) return undefined;
    return error.apply(this, args);
  };
  Object.defineProperty(filtered, '__mmProxyFilter', {value: true});
  target.error = filtered;
  return true;
}

/**
 * Wraps the error listeners of Next's rewrite proxy (next/dist/compiled/http-proxy, the only user is proxyRequest):
 * for a connection error on an HTTP response not yet started, the 500 "Internal Server Error" Next writes becomes the
 * 503 answer above. WebSocket upgrades (no ServerResponse) and errors after the answer started are left as they are.
 * Idempotent. `HttpProxy`: the proxy class (tests pass Next's own).
 */
function installProxyUnavailable(HttpProxy = require('next/dist/compiled/http-proxy')) {
  const proto = HttpProxy && HttpProxy.prototype;
  if (!proto || proto.__mmUnavailable) return false;
  const on = proto.on;
  proto.on = function patchedOn(event, listener, ...rest) {
    if (event !== 'error' || typeof listener !== 'function') return on.call(this, event, listener, ...rest);
    return on.call(this, event, function proxyError(err, req, res, ...more) {
      if (isUnreachable(err) && err && typeof err === 'object' && !err[PROXY_LOGGED]) {   // T-3599: one plain line
        proxyUnavailableLine(err, req, this && this.options && this.options.target);
        Object.defineProperty(err, PROXY_LOGGED, {value: true});
      }
      if (isUnreachable(err) && res && typeof res.setHeader === 'function' && !res.headersSent && !res.writableEnded) {
        const end = res.end;
        const body = JSON.stringify(unavailableBody(serviceOfPath(req && req.url)));
        res.end = function unavailableEnd() {   // Next's listener sets statusCode 500 and ends with its text: answer 503
          res.end = end;
          res.statusCode = 503;
          for (const [k, v] of Object.entries(unavailableHeaders())) res.setHeader(k, v);
          return end.call(res, body);
        };
      }
      return listener.call(this, err, req, res, ...more);
    }, ...rest);
  };
  Object.defineProperty(proto, '__mmUnavailable', {value: true});
  installProxyLogFilter();
  return true;
}

module.exports = {RETRY_AFTER_S, serviceLabel, serviceOfPath, unavailableBody, backendUnavailable, isUnreachable, neverConnected,
  writeFailed, installProxyUnavailable, installProxyLogFilter, proxyUnavailableLine, OUTAGE_GAP_MS};
