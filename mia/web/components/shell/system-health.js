import {overallChip} from '@/components/ai/model';
import {ageLabel, timestampAge} from '@/lib/ist-format';

// The Market panel's always-visible health pill (it left the footer, T-1399). The rail's top line also holds the
// session ("IN SESSION · 3 h 19 min left", up to 201 px of 259), so the pill is one fixed 32 px width: OK or one mark.
// The width never changes when the board read settles (no layout shift, T-452/T-1398) and the session never clips;
// the full words (System DEGRADED · 4 incidents today ...) are its title and aria-label.
const PILL_MARK = Object.freeze({'…': '…', OK: 'OK', FAULT: '✕', UNAVAILABLE: '—'});
export function systemPillText(short) {
  const word = String(short || '').replace(/^System /, '');
  return PILL_MARK[word] || '!';
}

// T-2132 (T-2126 gap): decisions holds the one alert service, so it cannot raise an alert about its own outage. The
// web front door can: its health read (GET /api/shell/health -> decisions' operations board) answers the ONE "backend
// not answering" 503 (lib/server/backend-unavailable.cjs) naming the decisions service. Then every page shows this line
// (no alert service needed); it goes with the next answer. A bad answer (500, unknown schema) is not an outage.
const DECISIONS_DOWN = /\bdecisions service is not answering\b/;
export function decisionsDownNotice(status) {
  const error = status?.operationsErrorInfo;
  if (!error || error.status !== 503 || !DECISIONS_DOWN.test(String(error.message || ''))) return null;
  return {text: 'The decisions service is not answering',
    line: 'ideas, alerts and the Desk are not updating until it answers again (retrying; System > Health has the restart)'};
}

// The same server-owned overall verdict that System's operations header displays.
export function systemHealthLine(status, now) {
  if (status?.operationsPending) return {short: 'System …', text: 'Reading system health', tone: 'info'};
  const board = status?.operations;
  const chip = overallChip(board?.header?.overall);
  const word = chip.label || chip.state;
  const stale = Boolean(board && status?.operationsError);
  const short = `System ${stale ? 'STALE' : word}`;
  const incidents = board?.header?.incidents_today?.count;
  const age = timestampAge(board?.computed_at, now);
  return {
    short,
    text: [short, stale ? `last status ${word}; latest check failed` : null,
      Number.isFinite(incidents) ? `${incidents} incident${incidents === 1 ? '' : 's'} today` : null,
      Number.isFinite(age.seconds) ? `checked ${ageLabel(age.seconds, now)} ago` : 'check time unavailable',
      age.title].filter(Boolean).join(' · '),
    tone: stale ? 'action' : chip.state === 'OK' ? 'ok' : chip.state === 'FAULT' ? 'critical' : 'action',
  };
}
