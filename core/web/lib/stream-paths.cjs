// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// T-2110: the ONE stream rule of the page timing (core/config/ui/perf-budget.json capture.streams). A long-lived stream
// (the price stream, the decisions event stream: an EventSource, a WebSocket or a text/event-stream answer) stays open
// by design, so it is never a data read and never part of a page's settled time; the beacon (lib/page-timing.ts) reports
// it as connection health (time to first event) and the smoke / perf probe (scripts/page-timing.cjs) only names it.
// CommonJS so the Node scripts can require it; the Python side (market_observability.page_timing) reads the same list.
const budget = require('../../config/ui/perf-budget.json');

const STREAMS = Object.freeze({pathSuffixes: [], contentType: 'text/event-stream',
  ...((budget.capture || {}).streams || {})});

/** True for a path (or URL) of one of the app's long-lived streams; the query and fragment are ignored. */
function isStreamPath(pathOrUrl) {
  const path = String(pathOrUrl || '').replace(/[?#].*$/, '');
  return STREAMS.pathSuffixes.some(suffix => path.endsWith(suffix));
}

/** True for a stream's content type (text/event-stream, any parameters). */
function isStreamType(contentType) {
  return String(contentType || '').split(';')[0].trim().toLowerCase() === STREAMS.contentType;
}

module.exports = {STREAMS, isStreamPath, isStreamType};
