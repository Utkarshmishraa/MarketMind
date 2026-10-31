// T-2132 (T-2126 gap): decisions holds the one alert service, so it cannot raise an alert about its own outage. The
// web front door can: its health read (GET /api/shell/health -> decisions' operations board) answers the ONE "backend
// not answering" 503 (lib/server/backend-unavailable.cjs) naming the decisions service by its compose name in the route
// table (T-2508: "ideas"). Then every page shows this line (no alert service needed); it goes with the next answer. A
// bad answer (500, unknown schema) is not an outage.
// T-2507 (design 8.1): the System pill that also lived here is gone; the Ready chip (lib/readiness.js) replaced it.
import {SERVICES} from '../../lib/front-door.cjs';

const DOWN_TEXT = `The ${SERVICES.orchestrator.compose} service is not answering`;
export function decisionsDownNotice(status) {
  const error = status?.operationsErrorInfo;
  if (!error || error.status !== 503 || !String(error.message || '').startsWith(DOWN_TEXT)) return null;
  return {text: DOWN_TEXT,
    line: 'ideas, alerts and the Desk are not updating until it answers again (retrying; System › Services and jobs has the restart)'};
}
