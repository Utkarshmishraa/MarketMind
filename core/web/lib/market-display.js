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
