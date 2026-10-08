import {istClock, istDate} from './ist-format';

// Presentation only: never approves a trade or changes strategy levels.
// 7 Oct: the "OLD / UNTIMED" caveat was printed for every trigger older than 15 minutes although entry_at is a real
// timestamp. Root cause: one label for two different facts. Now a missing time says UNTIMED, an old time shows its own
// date/clock, and a fresh trigger carries no caveat at all.
export function researchTiming(item, fallbackDate, now = new Date()) {
  const at = item.entry_at || item.timestamp || item.as_of || fallbackDate;
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(at || '');
  const parsed = dateOnly ? new Date(`${at}T15:30:00+05:30`) : new Date(at);
  const unknown = !at || !Number.isFinite(parsed.getTime());
  const today = new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(now);
  const stale = unknown || (dateOnly ? at !== today : now - parsed > 15 * 60 * 1000 || parsed > now);
  const status = String(item.status || 'UNKNOWN').toUpperCase();
  const exits = /STOP|CLOSED|EXIT|EXPIRED|INVALID|TARGET|CONVERTED|PARTIAL|PROFIT|TRAIL/.test(status);
  const watching = ['APPROACHING','WATCH_ONLY','WATCHLIST','WATCH_CE','WATCH_PE','WATCHING','ARMED','SETUP_FORMING','WAIT'].includes(status);
  const when = unknown ? '' : dateOnly || istDate(parsed) !== istDate(now) ? `${istDate(parsed)}${dateOnly ? '' : ` ${istClock(parsed)}`}` : istClock(parsed);
  const label = exits ? 'EXIT / REVIEW' : watching ? 'WATCH · NOT ENTERED'
    : unknown ? 'UNTIMED · DO NOT CHASE' : stale ? `TRIGGERED ${when} · DO NOT CHASE` : `TRIGGERED ${when}`;
  return {at, stale, unknown, when, label,
    note: exits ? 'Review the recorded lifecycle event; this is not a new entry.' : watching ? 'Wait for a new confirmed trigger and risk approval.' : 'A historical trigger is not approval to enter at the current price.'};
}

// Stocks (cash equity) and F&O (options) are listed apart; an option row never fills a stock slot.
export function isOptionRow(item) {
  if (item?.segment) return item.segment === 'FNO';
  return item?.horizon === 'OPTION' || /^(INTRADAY|STAGED)/.test(String(item?.family || ''));
}

export const RESEARCH_SHOWN = 6;
/** Every research row of a side in a segment (stocks / fno / all), before the rail's first-six cut. */
export function researchAll(data, side, segment) {
  if (segment === 'fno') return (data?.fno ? data.fno[side === 'buy' ? 'calls' : 'puts'] : (data?.[side] || []).filter(isOptionRow)) || [];
  if (segment === 'stocks') return (data?.stocks ? data.stocks[side] : (data?.[side] || []).filter(item => !isOptionRow(item))) || [];
  return data?.[side] || [];
}
export function researchRows(data, side, segment) {
  return researchAll(data, side, segment).slice(0, RESEARCH_SHOWN);
}
/** Rehearsal 9 Oct: the strip said "10 buy" while the rail heading said "6" (the first six of one segment). The rail
 * heading now says "6 of 10" when rows are cut, so both counts read the same. */
export function researchCountText(data, side, segment) {
  const total = researchAll(data, side, segment).length, shown = Math.min(total, RESEARCH_SHOWN);
  return total > shown ? `${shown} of ${total}` : String(total);
}

export function storyKey(item) {
  try { const url = new URL(item.url); url.hash = ''; return url.href; } catch { return item.id || item.title; }
}
export function mergeStories(previous, incoming) {
  const rows = new Map(previous.map(item => [storyKey(item), item]));
  incoming.forEach(item => rows.set(storyKey(item), item));
  return [...rows.values()];
}
