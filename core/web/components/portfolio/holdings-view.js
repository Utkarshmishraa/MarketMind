// T-2446 (Trades > Holdings redesign): the page model of the long-term holdings, pure (no DOM, no fetch). Kite's read-only
// holdings rows and the market news stories (already mapped, `symbols`) in; per-holding today's move, total P&L, share of
// the portfolio, sector, news on it, and the act-now / watch / info order out. Read only: nothing here is an order.
// No limit is invented (D-006: personal limits are advisory, and config has no holdings limit): "act now" is a holding that
// is down today AND below what you paid, not a percentage cut-off; concentration is shown as shares, never as "above a limit".
import {mapKiteHoldings} from './model.js';
import {storiesAbout} from '../../lib/story-match.js';

// T-2454: the server's own words (holdings_sync_service.SECTOR_NOT_KNOWN) for a stock outside the NSE industry list
export const SECTOR_UNAVAILABLE = 'Sector not known';
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const ordinal = (n) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'})[n % 10] || 'th'}`;

/** The sector the server sent (T-2454: the official NSE industry, with its source), or null: "Sector not known" (or an older
 * "Unknown") is not a sector. */
export function knownSector(row) {
  const s = String(row?.sector ?? '').trim();
  return !s || /^(unknown|sector not known|n\/a|na|none|-|—)$/i.test(s) ? null : s;
}

/**
 * @param rows    Kite holdings rows (the server's shape)
 * @param stories mapped news stories ({title, url, symbols, published, outlet})
 * @param closed  true when the market is closed: a fall is then "watch", not "act now" (nothing can change until the open)
 */
/** T-2507 C (design 8.2): the Needs a look rule in words, written on its card and its KPI (the act tier below, in session). */
export const NEEDS_A_LOOK_RULE = 'Down today and below your buy price';

export function buildHoldingsView({rows = [], stories = [], closed = false} = {}) {
  const {valued, total} = mapKiteHoldings(rows);
  const held = valued.filter((r) => r.marketValue !== null || (isNum(r.displayQuantity) && r.displayQuantity > 0));
  const base = total > 0 ? total : 0;
  // T-2507 audit M10: the one story-to-symbol matcher (lib/story-match.js)
  const news = storiesAbout(stories, held.map((r) => r.symbol || r.tradingsymbol).filter(Boolean));
  const holdings = held.map((r) => {
    const symbol = r.symbol || r.tradingsymbol || '';
    const cost = isNum(r.pnl) && r.marketValue !== null ? r.marketValue - r.pnl : null;
    const sector = knownSector(r);
    const items = (news.get(String(symbol).toUpperCase()) || [])
      .map((story) => ({title: story.title, url: story.url || null, published: story.published || '', outlet: story.outlet || ''}));
    const fellToday = isNum(r.dayChange) && r.dayChange < 0;
    const underwater = isNum(r.pnl) && r.pnl < 0;
    const tier = fellToday && underwater ? (closed ? 'watch' : 'act') : fellToday || items.length ? 'watch' : 'info';   // act = NEEDS_A_LOOK_RULE
    return {symbol, fellToday, underwater, sharesText: r.sharesText, soldText: r.soldText, marketValue: r.marketValue, dayChange: r.dayChange, dayChangeText: r.dayChangeText,
      pnl: r.pnl, pnlPct: cost > 0 ? (100 * r.pnl) / cost : null, pnlDirection: r.pnlDirection,
      weightPct: base > 0 && r.marketValue !== null ? (100 * r.marketValue) / base : null,
      sector, sectorText: sector || SECTOR_UNAVAILABLE, sectorSource: sector ? (r.sectorSource || null) : null, news: items, tier, why: ''};
  });
  const rank = {act: 0, watch: 1, info: 2};
  // order: act now, watch, info; inside a tier the biggest holding first, so the largest worry reads first
  holdings.sort((a, b) => rank[a.tier] - rank[b.tier] || (b.marketValue ?? -1) - (a.marketValue ?? -1));

  const byValue = holdings.filter((h) => h.weightPct !== null).sort((a, b) => b.weightPct - a.weightPct);
  // facts only, never advice: "down 12.0% from cost, down 2.5% today, 3rd largest holding" (T-2446, owner 30 Oct)
  for (const h of holdings) {
    const rank = byValue.indexOf(h) + 1;
    h.sizeRank = rank || null;
    const parts = [];
    if (isNum(h.pnlPct) && h.pnlPct < 0) parts.push(`down ${Math.abs(h.pnlPct).toFixed(1)}% from cost`);
    if (isNum(h.dayChange) && h.dayChange < 0) parts.push(`down ${Math.abs(h.dayChange).toFixed(1)}% today`);
    if (h.news.length) parts.push(`${h.news.length} news ${h.news.length === 1 ? 'story' : 'stories'}`);
    if (rank) parts.push(`${ordinal(rank)} largest holding`);
    h.why = parts.join(', ');
  }
  const topThreePct = byValue.slice(0, 3).reduce((s, h) => s + h.weightPct, 0);
  const sectorTotals = new Map();
  let unknownPct = 0;
  let unknownCount = 0;
  for (const h of byValue) {
    if (h.sector) sectorTotals.set(h.sector, (sectorTotals.get(h.sector) || 0) + h.weightPct);
    else { unknownPct += h.weightPct; unknownCount += 1; }
  }
  // T-2454: where the sectors come from (the server names its NSE list per row), each source once
  const sectorSources = [...new Set(holdings.map((h) => h.sectorSource).filter(Boolean))];
  const sectors = [...sectorTotals].map(([sector, pct]) => ({sector, pct})).sort((a, b) => b.pct - a.pct);
  // facts beside Needs a look (never advice): the biggest share of the holdings value and the biggest loss since bought
  const losses = holdings.filter((h) => isNum(h.pnl) && h.pnl < 0).sort((a, b) => a.pnl - b.pnl);
  const largestLoss = losses[0] ? {symbol: losses[0].symbol, pnl: losses[0].pnl, pnlPct: losses[0].pnlPct} : null;
  return {
    holdings, excluded: valued.length - held.filter((h) => h.marketValue !== null).length,
    actNow: holdings.filter((h) => h.tier === 'act'),
    // UI spec HO3 (16 Nov, off-market: KPI "Needs a look 0 stocks" while 12 holdings were down today and below cost): the
    // KPI counts the rule's holdings in and out of session; only their tier (act now / watch) follows the session
    needsLook: holdings.filter((h) => h.fellToday && h.underwater),
    watch: holdings.filter((h) => h.tier === 'watch'),
    info: holdings.filter((h) => h.tier === 'info'),
    withNews: holdings.filter((h) => h.news.length),
    concentration: {largest: byValue[0] ? {symbol: byValue[0].symbol, pct: byValue[0].weightPct} : null, topThreePct: byValue.length ? topThreePct : null,
      perStock: byValue.map((h) => ({symbol: h.symbol, pct: h.weightPct}))},
    largestLoss,
    sectors, sectorsKnown: sectors.length > 0, sectorSources,
    sectorCoverage: {known: holdings.filter((h) => h.sector).length, total: holdings.length},
    // T-2454: every holding without an official sector is counted, never folded into another sector
    sectorNote: unknownCount ? `${SECTOR_UNAVAILABLE}: ${unknownCount} holding${unknownCount === 1 ? '' : 's'}, ${unknownPct.toFixed(1)}% of the portfolio` : '',
  };
}
