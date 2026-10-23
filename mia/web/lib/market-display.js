import {istClock, istDate} from './ist-format';

// Presentation only: never approves a trade or changes strategy levels.
// 7 Oct: the "OLD / UNTIMED" caveat was printed for every trigger older than 15 minutes although entry_at is a real
// timestamp. Root cause: one label for two different facts. Now a missing time says UNTIMED, an old time shows its own
// date/clock, and a fresh trigger carries no caveat at all.
export function researchTiming(item, fallbackDate, now = new Date()) {
  const status = String(item.status || 'UNKNOWN').toUpperCase();
  const watching = ['APPROACHING','WATCH_ONLY','WATCHLIST','WATCH_CE','WATCH_PE','WATCHING','ARMED','SETUP_FORMING','WAIT'].includes(status);
  const exits = /STOP|CLOSED|EXIT|EXPIRED|INVALID|TARGET|CONVERTED|PARTIAL|PROFIT|TRAIL/.test(status);
  const at = watching ? item.approaching_at || item.watch_since || item.as_of || fallbackDate
    : exits ? item.closed_at || item.exited_at || item.as_of
      : item.triggered_at || item.entry_at || item.timestamp;
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(at || '');
  const parsed = at && !dateOnly ? new Date(at) : null;
  const unknown = !at || (parsed && !Number.isFinite(parsed.getTime()));
  const today = new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(now);
  const stale = unknown || (dateOnly ? at !== today : now - parsed > 15 * 60 * 1000 || parsed > now);
  const when = unknown ? '' : dateOnly ? `${istDate(new Date(`${at}T00:00:00+05:30`))} · time unavailable`
    : `${istDate(parsed)} ${istClock(parsed)} IST`;
  const label = exits ? `EXIT / REVIEW${when ? ` · ${when}` : ''}`
    : watching ? `${status === 'APPROACHING' ? 'APPROACHING' : 'WATCH'}${when ? ` · scan ${when}` : ' · time unavailable'} · NOT ENTERED`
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

function newsParts(item) {
  const parts = String(item?.source || '').split(/\s*\|\s*/).filter(Boolean);
  const feed = String(item?.feed || parts[0] || '').trim();
  const publisher = String(item?.publisher || (parts.length > 1 ? parts.at(-1) : parts[0]) || '').trim();
  return {feed, publisher};
}

/** T-1485: the outlet alone (the publisher), for the one-line story row; the feed that carried it is in the drawer. */
export function newsOutlet(item) {
  return newsParts(item).publisher || 'Publisher unavailable';
}

export function newsAttribution(item) {
  const {feed, publisher} = newsParts(item);
  if (!publisher) return 'Publisher unavailable';
  return feed && feed.toLowerCase() !== publisher.toLowerCase() ? `${publisher} · via ${feed}` : publisher;
}

export function feedResponseText(ingestion) {
  const count = (value) => Number.isFinite(Number(value)) ? Math.max(0, Math.floor(Number(value))) : 0;
  const responded = count(ingestion?.sourceCount);
  const total = Math.max(responded, count(ingestion?.activeSources) || count(ingestion?.sourcesCompleted) || responded);
  return `${responded} of ${total} feeds responded`;
}

export function reportedOutletsText(item) {
  const count = Number.isFinite(Number(item?.verification?.sourceCount))
    ? Math.max(0, Math.floor(Number(item.verification.sourceCount))) : 0;
  return `Reported by ${count} outlet${count === 1 ? '' : 's'} (not fact verification)`;
}

export function indiaImpactLabel(context) {
  const channel = String(context?.channel || 'unspecified channel').trim();
  return `MarketMind keyword rule · possible channel: ${channel} · not proven cause.`;
}

export function mergeStories(previous, incoming) {
  const rows = new Map(previous.map(item => [storyKey(item), item]));
  incoming.forEach(item => rows.set(storyKey(item), item));
  return [...rows.values()];
}

/** Publication time is the story order; undated or invalid timestamps stay at the end in their prior order. */
export function sortStoriesByPublication(items) {
  return items.map((item, index) => ({item, index, time: Date.parse(item?.publishedAt || '')}))
    .sort((a, b) => {
      const aKnown = Number.isFinite(a.time), bKnown = Number.isFinite(b.time);
      if (aKnown !== bKnown) return aKnown ? -1 : 1;
      if (!aKnown) return a.index - b.index;
      return b.time - a.time || a.index - b.index;
    })
    .map(row => row.item);
}
