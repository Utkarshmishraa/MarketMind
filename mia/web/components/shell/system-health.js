// T-2132 (T-2126 gap): decisions holds the one alert service, so it cannot raise an alert about its own outage. The
// web front door can: its health read (GET /api/shell/health -> decisions' operations board) answers the ONE "backend
// not answering" 503 (lib/server/backend-unavailable.cjs) naming the decisions service. Then every page shows this line
// (no alert service needed); it goes with the next answer. A bad answer (500, unknown schema) is not an outage.
// T-2507 (design 8.1): the System pill that also lived here is gone; the Ready chip (lib/readiness.js) replaced it.
const DECISIONS_DOWN = /\bdecisions service is not answering\b/;
export function decisionsDownNotice(status) {
  const error = status?.operationsErrorInfo;
  if (!error || error.status !== 503 || !DECISIONS_DOWN.test(String(error.message || ''))) return null;
  return {text: 'The decisions service is not answering',
    line: 'ideas, alerts and the Desk are not updating until it answers again (retrying; System › Services and jobs has the restart)'};
}
