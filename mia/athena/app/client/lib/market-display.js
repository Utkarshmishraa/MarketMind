// Presentation only: never approves a trade or changes strategy levels.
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
  return {at, stale, unknown, label: exits ? 'EXIT / REVIEW' : watching ? 'WATCH · NOT ENTERED' : stale ? 'OLD / UNTIMED · DO NOT CHASE' : 'TRIGGER RECORDED · VERIFY',
    note: exits ? 'Review the recorded lifecycle event; this is not a new entry.' : watching ? 'Wait for a new confirmed trigger and risk approval.' : 'A historical trigger is not approval to enter at the current price.'};
}

// Stocks (cash equity) and F&O (options) are listed apart; an option row never fills a stock slot.
export function isOptionRow(item) {
  if (item?.segment) return item.segment === 'FNO';
  return item?.horizon === 'OPTION' || /^(INTRADAY|STAGED)/.test(String(item?.family || ''));
}

export function researchRows(data, side, segment) {
  if (segment === 'fno') {
    const rows = data?.fno ? data.fno[side === 'buy' ? 'calls' : 'puts'] : (data?.[side] || []).filter(isOptionRow);
    return (rows || []).slice(0, 6);
  }
  if (segment === 'stocks') {
    const rows = data?.stocks ? data.stocks[side] : (data?.[side] || []).filter(item => !isOptionRow(item));
    return (rows || []).slice(0, 6);
  }
  return (data?.[side] || []).slice(0, 6);
}

export function storyKey(item) {
  try { const url = new URL(item.url); url.hash = ''; return url.href; } catch { return item.id || item.title; }
}
export function mergeStories(previous, incoming) {
  const rows = new Map(previous.map(item => [storyKey(item), item]));
  incoming.forEach(item => rows.set(storyKey(item), item));
  return [...rows.values()];
}
