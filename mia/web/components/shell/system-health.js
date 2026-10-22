import {overallChip} from '@/components/ai/model';
import {ageLabel, timestampAge} from '@/lib/ist-format';

// Every short form the footer pill can show. The pill stacks them in one grid cell so it keeps one width when the
// board read settles (pending -> OK / UNAVAILABLE): the right-aligned footer must not shift (T-895 no layout shift).
export const SYSTEM_SHORTS = Object.freeze(['System …', 'System OK', 'System DEGRADED', 'System FAULT', 'System UNAVAILABLE', 'System STALE']);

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
