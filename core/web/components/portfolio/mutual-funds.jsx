// T-3584 (owner 14 Nov 2026): the "Mutual funds" card of Trades › Holdings, one per Kite account (never added together).
// Kite's own numbers (Kite Connect v3 mutual funds, https://kite.trade/docs/connect/v3/mutual-funds/, retrieved
// 2026-11-14): pnl, last_price (the NAV) and last_price_date as Kite sent them; the server's only sums are the card
// totals (value = units x Kite's NAV per fund; P&L = Kite's pnl added up). Read only. On a viewer host (showRupees not
// true) every rupee figure is hidden: the fund and SIP counts stay.
import {exactMoney, fixed} from '@/lib/ui-core/money.js';
import {dayLabel} from '@/lib/market-calendar.js';
import EmptyState from '@/components/ui/EmptyState';
import {Chip} from '@/components/ui';

const HIDDEN = 'Rupee figures hidden on this host';
const PER = {monthly: 'a month', weekly: 'a week', quarterly: 'a quarter'};
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** "NAV of Fri 13 Nov", or the range when Kite's funds carry different NAV days; Kite's own text when not a day. */
export function navDateText(dates = []) {
  const shown = dates.map(d => dayLabel(d) || d).filter(Boolean);
  if (!shown.length) return 'NAV date not sent by Kite';
  return shown.length === 1 ? `NAV of ${shown[0]}` : `NAV of ${shown[0]} to ${shown[shown.length - 1]}`;
}

/** The active SIPs in words: "2 active SIPs · ₹1,000.00 a month · ₹500.00 a week" (rupees only when shown). */
export function sipText(summary, showRupees) {
  const n = summary?.activeSips || 0;
  if (!n) return summary?.pausedSips ? `No active SIPs · ${summary.pausedSips} paused` : 'No active SIPs';
  const parts = [plural(n, 'active SIP', 'active SIPs')];
  if (showRupees === true) {
    for (const [freq, amount] of Object.entries(summary.commitment || {})) parts.push(`${exactMoney(amount)} ${PER[freq] || freq}`);
  }
  if (summary.pausedSips) parts.push(`${summary.pausedSips} paused`);
  return parts.join(' · ');
}

export function MutualFundsBody({account, showRupees = false}) {
  const s = account.summary || {};
  const rupees = showRupees === true;
  if (!account.funds?.length && !account.sips?.length) return <EmptyState title="No mutual funds in Kite" reason="Kite lists no fund units or SIPs" />;
  return <section aria-label="Mutual funds from Kite" data-testid="mf-body" data-account={account.id}>
    <p className="ui-state" role="status" data-testid="mf-summary">
      {plural(s.funds || 0, 'fund', 'funds')}
      {rupees ? <> · value {s.value == null ? '—' : exactMoney(s.value)} · P&amp;L {s.pnl == null ? '—' : exactMoney(s.pnl, {sign: true})}</> : <> · {HIDDEN}</>}
    </p>
    <p className="ui-state" data-testid="mf-nav-date">{navDateText(s.navDates)}{s.unvalued ? ` · ${s.unvalued} without a NAV` : ''}</p>
    <p className="ui-state" data-testid="mf-sips">{sipText(s, showRupees)}</p>
    {account.funds?.length ? <table aria-label="Mutual funds from Kite" data-testid="mf-table">
      <thead><tr>
        <th scope="col">FUND</th>
        <th scope="col">UNITS</th>
        {rupees && <th scope="col">NAV</th>}
        {rupees && <th scope="col">VALUE</th>}
        {rupees && <th scope="col">P&amp;L</th>}
      </tr></thead>
      <tbody>{account.funds.map((f, i) => <tr data-testid="mf-row" key={`${f.isin || f.fund}-${f.folio || i}`}>
        <td>{f.fund || f.isin}</td>
        <td data-label="UNITS">{f.units == null ? '—' : fixed(f.units, 3)}</td>
        {rupees && <td data-label="NAV">{f.nav == null ? '—' : exactMoney(f.nav, {digits: 4})}</td>}
        {rupees && <td data-label="VALUE">{f.value == null ? '—' : exactMoney(f.value)}</td>}
        {rupees && <td data-label="P&L" data-dir={f.pnl > 0 ? 'up' : f.pnl < 0 ? 'down' : undefined}>{f.pnl == null ? '—' : exactMoney(f.pnl, {sign: true})}</td>}
      </tr>)}</tbody>
    </table> : null}
  </section>;
}

/** The Mutual funds card(s) for the viewer's account choice ('a', 'b', 'both'): one card per account, the account
 *  named when more than one is registered. None while the read has not answered; an unreadable read is one card. */
export function mutualFundsCards(data, {showRupees = false, choice = 'both', pending = false} = {}) {
  if (pending) return [];
  const accounts = Array.isArray(data?.accounts) ? data.accounts : null;
  if (!accounts) return [{id: 'mf', title: 'Mutual funds', state: 'na', reason: 'Kite mutual funds could not be read',
    body: <p className="ui-state" role="status">Kite mutual funds could not be read</p>}];
  const many = accounts.length > 1;
  const one = many && choice !== 'both' ? accounts.filter(a => a.letter === choice) : [];
  const shown = one.length ? one : accounts;
  return shown.map((a, i) => ({id: i === 0 ? 'mf' : `mf-${a.id}`, title: many ? `Mutual funds · ${a.label || a.id}` : 'Mutual funds',
    ...(a.ok ? {} : {state: 'na', reason: a.detail || 'Not read'}),
    chip: <Chip tone={a.ok ? 'ok' : 'info'}>{a.ok ? 'read-only' : a.loggedIn === false ? 'not logged in' : 'not read'}</Chip>,
    body: a.ok ? <MutualFundsBody account={a} showRupees={showRupees} />
      : <p className="ui-state" role="status" data-testid="mf-unread">{a.detail || 'Not read'}</p>}));
}
