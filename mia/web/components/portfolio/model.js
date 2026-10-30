import {istDate} from '../../lib/ist-format.js';
const numberOrZero = (value) => (Number.isFinite(Number(value)) ? Number(value) : 0);

export function mapPortfolioReadState({isLoading = false, isError = false, data} = {}) {
  if (isLoading) return {state: 'loading', rows: [], reason: null};
  if (isError) return {state: 'error', rows: [], reason: 'Portfolio data could not be loaded.'};
  const rows = Array.isArray(data?.rows) ? data.rows : [];
  return rows.length ? {state: 'normal', rows, reason: null} : {state: 'empty', rows, reason: null};
}

export function summarizeHoldings(rows = []) {
  const totalInvested = rows.reduce((sum, row) => sum + numberOrZero(row.invested), 0);
  const totalCurVal = rows.reduce((sum, row) => sum + numberOrZero(row.curVal), 0);
  const totalPnl = totalCurVal - totalInvested;
  const totalPnlPct = totalInvested > 0 ? (totalPnl / totalInvested) * 100 : 0;
  const dayGain = rows.reduce((sum, row) => sum + (numberOrZero(row.dayChg) / 100) * numberOrZero(row.curVal), 0);
  const winners = rows.filter((row) => numberOrZero(row.pnl) >= 0).length;
  return {totalInvested, totalCurVal, totalPnl, totalPnlPct, dayGain, winners, losers: rows.length - winners};
}

export function dayGainPercentage(summary) {
  const dayBase = summary.totalCurVal - summary.dayGain;
  return dayBase > 0 ? (summary.dayGain / dayBase) * 100 : 0;
}

export function mapPortfolioView({rows = [], filter = '', viewMode = 'all', sortBy = 'pnl', sortDir = 'desc'} = {}) {
  const needle = filter.toUpperCase();
  const filtered = rows.filter((row) => {
    if (needle && !String(row.instrument || '').includes(needle)) return false;
    if (viewMode === 'winners') return numberOrZero(row.netChg) >= 0;
    if (viewMode === 'losers') return numberOrZero(row.netChg) < 0;
    return true;
  });
  const sorted = [...filtered].sort((left, right) => {
    const a = left[sortBy], b = right[sortBy];
    const cmp = typeof a === 'string' ? String(a || '').localeCompare(String(b || '')) : numberOrZero(a) - numberOrZero(b);
    return sortDir === 'asc' ? cmp : -cmp;
  });
  const summary = summarizeHoldings(rows);
  const facts = portfolioFacts(rows, summary);
  const dayGainPct = dayGainPercentage(summary);
  return {filtered, sorted, summary, ...facts, dayGainPct};
}

export function applyLivePrices(rows = [], prices = []) {
  const bySymbol = new Map(prices.map((price) => [String(price.symbol || '').toUpperCase(), price]));
  return rows.map((row) => {
    const price = bySymbol.get(String(row.instrument || '').toUpperCase());
    if (!price || !Number(price.ltp)) return row;
    const quantity = numberOrZero(row.qty);
    const invested = numberOrZero(row.invested);
    const ltp = numberOrZero(price.ltp);
    const curVal = quantity * ltp;
    const pnl = curVal - invested;
    const netChg = invested > 0 ? (pnl / invested) * 100 : 0;
    const dayChg = Number.isFinite(Number(price.changePercent)) ? Number(price.changePercent) : numberOrZero(row.dayChg);
    return {...row, ltp, curVal, pnl, netChg, dayChg, priceAt: price.priceAt || null, priceCheckedAt: price.receivedAt || null};
  });
}

export function portfolioFacts(rows = [], summary = summarizeHoldings(rows)) {
  const totalValue = rows.reduce((sum, row) => sum + numberOrZero(row.curVal), 0);
  const topThree = [...rows].sort((a, b) => numberOrZero(b.curVal) - numberOrZero(a.curVal)).slice(0, 3);
  const topThreeValue = topThree.reduce((sum, row) => sum + numberOrZero(row.curVal), 0);
  const concentration = totalValue > 0 ? (topThreeValue / totalValue) * 100 : 0;
  const winRate = rows.length ? (summary.winners / rows.length) * 100 : 0;
  const best = [...rows].sort((a, b) => numberOrZero(b.netChg) - numberOrZero(a.netChg))[0] || null;
  const worst = [...rows].sort((a, b) => numberOrZero(a.netChg) - numberOrZero(b.netChg))[0] || null;
  return {
    best, worst, topThree, concentration, winRate,
    concentrationRisk: concentration > 60 ? 'HIGH' : concentration > 40 ? 'MODERATE' : 'LOW',
    health: winRate >= 60 ? 'HEALTHY' : winRate >= 40 ? 'MIXED' : 'STRESSED',
  };
}

export function buildManualHolding(form, id) {
  const quantity = numberOrZero(form.qty);
  const avgCost = numberOrZero(form.avgCost);
  const ltp = numberOrZero(form.ltp) || avgCost;
  const invested = quantity * avgCost;
  const curVal = quantity * ltp;
  const pnl = curVal - invested;
  const netChg = invested > 0 ? (pnl / invested) * 100 : 0;
  return {id, instrument: String(form.instrument || '').trim().toUpperCase(), qty: quantity, avgCost, ltp, invested, curVal, pnl, netChg, dayChg: numberOrZero(form.dayChg)};
}

const ALLOCATION_COLORS = ['var(--buy-text)', 'var(--muted)', 'var(--buy-text)', 'var(--watch-text)', 'var(--sell-text)', 'var(--buy-text)'];
export function holdingValue(value) {
  return value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value)) ? Number(value) : null;
}

/** T-2389: shares sold from a holding and not settled yet (the server's soldQuantity, Kite used_quantity) are never
 *  counted as held (the server's `quantity` is the shares still held); said as "sold 6, settles 31 Oct". */
export function soldText(row) {
  const sold = holdingValue(row.soldQuantity);
  if (!sold || sold <= 0) return '';
  const on = istDate(row.soldSettlesOn);
  return `sold ${sold.toFixed(0)}, ${on ? `settles ${on}` : 'not settled yet'}`;
}

/** T-1604: "1 share", "3 shares" (whole shares as Kite sends them); one wording for the holding cards and the Kite table. */
export function sharesText(quantity) {
  const q = holdingValue(quantity);
  return q == null ? '— shares' : `${q.toFixed(0)} ${q === 1 ? 'share' : 'shares'}`;
}

export function mapKiteHoldings(rows = []) {
  const valued = rows.map((row) => {
    const quantity = holdingValue(row.quantity);   // the server's shares held (T-2389: sold shares excluded there)
    const ltp = holdingValue(row.ltp);
    const marketValue = quantity !== null && ltp !== null && quantity > 0 && ltp > 0 ? quantity * ltp : null;
    const dayChange = holdingValue(row.dayChangePct);
    const pnl = holdingValue(row.pnl);
    return {
      ...row,
      displayQuantity: quantity,
      sharesText: sharesText(quantity),
      soldText: soldText(row),
      marketValue,
      dayChange,
      dayDirection: dayChange == null ? 'flat' : dayChange > 0 ? 'up' : dayChange < 0 ? 'down' : 'flat',
      dayChangeText: dayChange == null ? '—' : `${dayChange >= 0 ? '+' : '−'}${Math.abs(dayChange).toFixed(2)}%`,
      dayChangeAccessible: dayChange == null ? 'Day change unavailable' : `Day change ${dayChange >= 0 ? '+' : '−'}${Math.abs(dayChange).toFixed(2)} percent`,
      dayChangeBar: dayChange == null ? 0 : Math.min(100, Math.abs(dayChange) / 5 * 100),
      pnlDirection: pnl == null ? 'flat' : pnl > 0 ? 'up' : pnl < 0 ? 'down' : 'flat',
      pnl,
      t1Visible: holdingValue(row.t1Quantity) > 0,
      pledgedVisible: holdingValue(row.pledgedQuantity) > 0,
    };
  });
  const allocation = valued.filter((row) => row.marketValue !== null);
  const total = allocation.reduce((sum, row) => sum + row.marketValue, 0);
  let cursor = 0;
  const slices = allocation.map((row, index) => {
    const start = cursor;
    const pct = total > 0 ? row.marketValue / total * 100 : 0;
    cursor += pct;
    return {row, pct, color: ALLOCATION_COLORS[index % ALLOCATION_COLORS.length], start, end: cursor};
  });
  return {valued, allocation, total, slices, gradient: slices.map((slice) => `${slice.color} ${slice.start}% ${slice.end}%`).join(', ')};
}

export function portfolioDecisionFields(decision) {
  const explicit = Number(decision?.investmentReadiness?.value);
  const coverage = decision?.evidenceCoverage || [];
  const readiness = Number.isFinite(explicit)
    ? Math.max(0, Math.min(100, explicit))
    : coverage.length ? Math.round(coverage.reduce((sum, layer) => sum + Number(layer?.completion || 0), 0) / coverage.length) : 0;
  const missingLayers = coverage.filter((layer) => Number(layer?.completion || 0) < 100).map((layer) => layer?.layer).filter(Boolean);
  return {readiness, missingLayers};
}

export function livePriceState(data, isError) {
  if (isError) return 'UNAVAILABLE';
  const prices = Array.isArray(data?.prices) ? data.prices : [];
  if (prices.some((price) => Number(price?.ltp || 0) > 0 && price?.ohlcFresh)) return 'LIVE';
  if (prices.some((price) => Number(price?.ltp || 0) > 0)) return 'STALE';
  return 'UNAVAILABLE';
}

export function livePriceCounts(data) {
  const prices = Array.isArray(data?.prices) ? data.prices : [];
  return {
    freshCount: prices.filter((price) => Number(price?.ltp || 0) > 0 && price?.ohlcFresh).length,
    snapshotCount: prices.filter((price) => Number(price?.ltp || 0) > 0 && !price?.ohlcFresh).length,
  };
}
