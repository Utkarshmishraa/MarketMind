// T-3757: the check before you trade (GET /api/ideas/pretrade, ideas/pretrade.py): the address and the served lines as
// fact rows. Words come from the server; this only adds each line's own time and keeps its source. Information only:
// no advice, no approval, no order. Pure.
import {ideasBaseUrl} from '@/lib/backend-transport';
import {istDateTime} from '@/lib/ist-format.js';

/** The read's address for a contract code, a lot count and an optional stop price. */
export function pretradeUrl({contract, lots, stop}) {
  const params = new URLSearchParams({contract: String(contract || '').slice(0, 60)});
  const n = Number(lots);
  if (Number.isInteger(n) && n >= 1) params.set('lots', String(n));
  const s = Number(stop);
  if (stop !== '' && stop !== null && stop !== undefined && Number.isFinite(s) && s > 0) params.set('stop', String(s));
  return `${ideasBaseUrl()}/api/ideas/pretrade?${params}`;
}

/** One fact row per served line: the line's words with its own time, its source as the hint; a line not read is muted. */
export function pretradeRows(body) {
  return (body?.lines || []).map(line => {
    const at = istDateTime(line.as_of);
    return {key: line.key, label: line.label, value: at ? `${line.text} · as of ${at}` : line.text,
      tone: line.state === 'READ' ? 'info' : 'muted', hint: line.source ? `Source: ${line.source}` : undefined};
  });
}
