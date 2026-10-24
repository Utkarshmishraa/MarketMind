// T-1627 (22 Oct 12:18:44, live: a read through the front door answered 500 while the decisions service restarted): the
// ONE "backend not answering" answer of the web server. When a service cannot be reached (connection refused, reset,
// timed out: it is restarting or down), the front door answers 503 Service Unavailable with a Retry-After header and a
// plain `detail` that names the service, so every page's read error (lib/get-json readError shows `detail`) says
// "restarting, retrying" instead of a bare 500 / "Internal Server Error". Used by
//   - the route handlers (app/api/*, lib/server/*): backendUnavailable(service) is their answer when fetch() throws;
//   - the proxied paths (next.config.js rewrites of /mia-backend/*): Next's rewrite proxy answers every proxy error with
//     a hard-coded 500 (next/dist/server/lib/router-utils/proxy-request.js), so installProxyUnavailable() turns that
//     answer into this one for a connection error. Pinned by tests/t1627-backend-unavailable.test.js, which drives Next's
//     own proxyRequest against a closed port (a Next upgrade that changes the proxy fails that test, not production).
// CommonJS so next.config.js can require it. Read-only: it only shapes an error answer.
const {SERVICES, proxyTarget, isProxiedPath} = require('../front-door.cjs');

/** Seconds a client should wait before it reads again (a container restart takes a few seconds; pages poll anyway). */
const RETRY_AFTER_S = 5;
// errors that mean "nobody answered" (the service is restarting or down), as opposed to a bad answer
const UNREACHABLE = new Set(['ECONNREFUSED', 'ECONNRESET', 'ETIMEDOUT', 'EHOSTUNREACH', 'ENOTFOUND', 'EAI_AGAIN', 'EPIPE',
  'UND_ERR_CONNECT_TIMEOUT', 'UND_ERR_SOCKET']);
// Review 24 Oct: for a WRITE only these mean "the connection was never made, so the request was never sent". A timeout or
// a reset can come after the service received the POST (an approval or an ack may have been applied), so a write that
// failed that way has an unknown outcome and must not be answered "not reached" or invite a blind retry.
const NEVER_CONNECTED = new Set(['ECONNREFUSED', 'ENOTFOUND', 'EAI_AGAIN', 'EHOSTUNREACH', 'UND_ERR_CONNECT_TIMEOUT']);

/** The service's name as the stack and the System page call it (compose name: decisions, server, trades, ...). */
function serviceLabel(service) {
  return (SERVICES[service] && SERVICES[service].compose) || 'MarketMind';
}

/** The service a front-door path goes to (a /mia-backend/<name> prefix or the framed Desk's paths), else null. */
function serviceOfPath(url) {
  const path = String(url || '').split('?')[0];
  const target = proxyTarget(path);
  if (target) return target[0];
  return isProxiedPath(path) ? 'orchestrator' : null;   // the same-origin API paths (same_origin_api) go to decisions
}

/** "The MarketMind server" / "The decisions service": how an answer names the service. */
function serviceName(service) {
  return serviceLabel(service) === 'server' ? 'MarketMind server' : `${serviceLabel(service)} service`;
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
  return true;
}

module.exports = {RETRY_AFTER_S, serviceLabel, serviceOfPath, unavailableBody, backendUnavailable, isUnreachable, neverConnected,
  writeFailed, installProxyUnavailable};
