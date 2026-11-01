import {istDate} from '../../lib/ist-format.js';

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
  return {valued, allocation, total};
}
