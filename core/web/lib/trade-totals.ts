// Owner 8 Nov 2026 (Trades rebuild): today and week totals of your trades, as the KPI strip shows them. The trades
// service computes them once (core/trades/view_parts.py totals, in the Trades page's one view read); this one small
// module says them in words for every page that shows them, so no page works them out again. Formatting only: no sum,
// no rule. Decision support only: nothing here places, modifies or cancels an order.
import {kpiMoney} from '@/lib/ui-core/money.js';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const count = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;
const MONEY_RULES = [{op: '<', value: 0, state: 'crit'}, {op: '>', value: 0, state: 'ok'}];

/** The (?) text of each tile: what it is, where it comes from, what red means (T-2567: one map, one text a tile). */
export const TRADES_KPI_HELP: Readonly<Record<string, string>> = Object.freeze({
  // T-3400 (live 12 Nov: B's "Net today" -80,707 with 0 trades beside open P&L -80,621): the figure is Kite's positions
  // P&L (trades closed today plus each open position from its own entry, as Kite shows it) minus today's charges
  // T-3811 (live 17 Nov: "-₹1.49 L · 21 trades" beside "Net this week -₹1.79 L · 21 trades" for one Monday): the day
  // figure is the day's Kite positions P&L (the trades closed that day, the part already sold of an open position and the
  // open rest at its last price, a contract carried from an earlier day on Kite's book basis) less the day's charges;
  // the week tile adds each closed trade's whole result from its own entry. The two differ by the open positions and
  // the carried contracts' earlier days; each tile says which it is.
  today: "Your Kite positions P&L of the day less its charges: trades closed that day plus each open position from its own entry (the part sold and the rest). Not the sum of the closed trades: the week tile adds those, each from its entry; red means a loss.",
  open: 'What your open positions make now, from the price shown on each. Red means they are below your entry in total.',
  week: 'Your trades closed since Monday, each from its own entry (a trade carried in from an earlier day counts its whole result) and after its charges, from your Kite fills; open positions are apart. Red means a loss this week.',
  // T-3582: Kite's day / M2M view, apart from the figure above, never added to it
  m2m: "Today's move before charges, as Kite's day view shows it: trades closed today plus each open position marked from the previous session's close, not from its entry. Red means a loss today.",
  // T-4013 (owner 17 Nov 2026): the day's result after costs: the M2M tile less today's charges, per account
  after: "Today's move as Kite's day view shows it, less the charges of today's orders, from Kite and your fills. Red means you are down today after charges.",
});

// Review 14 Nov 2026: "Net today" read like the day's move, but the figure sums the trades closed today and each open
// position from its OWN entry, less today's charges; the tile now says exactly that. Today's M2M from the previous
// close is a different figure: its own labelled tile (T-3582), never mixed into this one.
export const TODAY_LABEL = "Positions P&L from entry, less today's charges";
const dayLabel = (label: unknown): string => `Positions P&L from entry, less charges · ${label}`;
export const M2M_LABEL = "Today's M2M (before charges)";
const m2mDayLabel = (label: unknown): string => `M2M before charges · ${label || 'last session'}`;
export const AFTER_LABEL = 'Today after charges';
const afterDayLabel = (label: unknown): string => `After charges · ${label || 'last session'}`;

/** The session the totals' figures belong to (the service's calendar): the week's end of the one account's block, or,
 *  under Both (``accounts``, T-3419), of the first account's block, which has the same session. T-4219 follow-up (live
 *  19 Nov: Both's "Closed · Thu 19 Nov" listed 301 trades of many days while Account B alone said 23): under Both the
 *  list had no session and filtered nothing. null when no block has one. */
export function sessionOf(part: Served | null | undefined): string | null {
  const blocks: Served[] = Array.isArray(part?.accounts) ? part.accounts : part ? [part] : [];
  return blocks.map((b) => b?.week?.to).find((to) => typeof to === 'string' && to) || null;
}

/** "3 trades · 2 won · 1 lost" (the counts the service sent). */
export function tradesWords(t: Served = {}): string {
  if (!isNum(t.trades)) return '';
  return [count(t.trades, 'trade'), isNum(t.won) ? `${t.won} won` : '', isNum(t.lost) ? `${t.lost} lost` : '']
    .filter(Boolean).join(' · ');
}

/** The day tile's line: the trade counts, and with no trade closed but positions open, what the figure then is. */
export function dayWords(t: Served = {}): string {
  if (t.trades === 0 && isNum(t.open) && t.open !== 0) return 'No trade closed · open positions from entry';
  if (isNum(t.trades) && t.trades > 0 && isNum(t.open) && t.open !== 0) return `${t.trades} closed + open positions`;   // T-3811
  return tradesWords(t);
}

/** T-3584: where the M2M figure comes from, said on the tile: Kite's own m2m (preferred), else worked out from your
 *  fills (the fallback); no figure, no source. */
export function m2mSource(t: Served = {}): string | undefined {
  if (!isNum(t.m2m)) return undefined;
  if (t.m2m_source === 'kite') return 'from Kite';
  // T-4309 item 7 (live 20 Nov: Account A, futures carried and no order that day, "worked out from your fills"): with no order
  // today there are no fills to work from; the figure is the open positions' move since the last close
  return isNum(t.charges) && t.charges === 0 ? "the open positions' move since the last close (Kite m2m not read)"
    : 'worked out from your fills (Kite m2m not read)';
}

/** T-4013: what the after-charges figure is made of, on its tile: the M2M's source and today's charges (worked out
 *  from your fills); no figure, no source. */
export function afterSource(t: Served = {}): string | undefined {
  if (!isNum(t.after_charges)) return undefined;
  const noOrders = isNum(t.charges) && t.charges === 0;
  const move = t.m2m_source === 'kite' ? 'Kite M2M' : noOrders ? "Day move of the open positions, not from fills" : 'M2M from your fills';
  // live 19 Nov: Account A's "+47,046 less ₹0 charges" read as an unread figure; the service's charges are the sum of
  // today's orders' charges, so zero is "no order of this account today" (a figure not read is null and says why)
  if (isNum(t.charges) && t.charges === 0) return `${move} · no orders today, so no charges`;
  return isNum(t.charges) ? `${move} less ${kpiMoney(t.charges)} charges` : move;
}

/** T-3584: the M2M tile's (?) text; when Kite's figure and ours are both known and more than a rupee apart, the gap. */
export function m2mHelp(t: Served = {}): string {
  const gap = t.m2m_difference;
  if (!isNum(gap) || !isNum(t.m2m_worked_out)) return TRADES_KPI_HELP.m2m;
  return `${TRADES_KPI_HELP.m2m} Kite's figure differs from the one worked out from your fills (${kpiMoney(t.m2m_worked_out, {sign: true})}) by ${kpiMoney(gap, {sign: true})}.`;
}

/** The totals part as KPI items (components/ui/KpiStrip). `part` = view.parts.totals; null while it is read. */
type Tile = (id: string, label: string, value: unknown, extra?: Served) => Served;
export function totalsKpis(part: Served | null | undefined, {loading = false, builtAt = null}: {loading?: boolean; builtAt?: unknown} = {}): Served[] {
  const tile: Tile = (id, label, value, extra = {}) => ({id, label, help: TRADES_KPI_HELP[id], value: isNum(value) ? kpiMoney(value, {sign: true}) : null,
    numeric: isNum(value) ? value : null, changeKind: 'money', rules: MONEY_RULES, asOf: builtAt, ...extra});
  if (!part || part.state === 'unreadable') {
    const reason = part?.reason || (loading ? undefined : 'Not read yet.');
    return [tile('today', TODAY_LABEL, null, {loading, reason}), tile('open', 'Open P&L', null, {loading, reason}),
      tile('week', 'Net this week', null, {loading, reason})];
  }
  // T-3419 (owner 12 Nov 2026): Both = each Kite account's own three tiles, side by side, named; never one mixed total
  if (Array.isArray(part.accounts)) return part.accounts.flatMap((block: Served) => accountTiles(tile, block, accountLead(block.account)));
  return accountTiles(tile, part, '');
}

/** T-3811 (live 19 Nov, Both accounts: "Net P&L from entry +70,315" beside "Net P&L from entry -26,335", the account only
 *  in the tooltip): under Both a tile's label LEADS with its account's letter ("A: Open P&L"). A name at the end was the
 *  part the strip cut off (a label keeps its head: layout.json text.kpiLabelMax); the account's full name leads the
 *  tile's help. */
export function accountLead(account: Served | null | undefined): string {
  const letter = String(account?.letter || '').toUpperCase();
  return letter ? `${letter}: ` : account?.label ? `${account.label}: ` : '';
}

/** One account's tiles (net today, today's M2M when the service sends it, open P&L, net this week); `scope` names
 * the account under Both. Off-market the day tiles name the session's date. */
function accountTiles(tile: Tile, block: Served, scope: string): Served[] {
  const {today = {}, week = {}} = block;
  const closed = today.is_today === false;
  const id = (k: string): string => (scope ? `${k}-${block.account?.letter || block.account?.id}` : k);
  const whose = scope && block.account?.label ? `${block.account.label}. ` : '';
  const m2m = 'm2m' in today ? [tile(id('m2m'), scope + (closed ? m2mDayLabel(today.label) : M2M_LABEL),
    isNum(today.m2m) ? today.m2m : null, {help: whose + m2mHelp(today), closed, change: m2mSource(today),
      reason: isNum(today.m2m) ? undefined : today.m2m_reason || 'Not known yet.'})] : [];
  // T-4013: beside the M2M, the same move less today's charges (the service's figure; a part not known says which)
  const after = 'm2m' in today ? [tile(id('after'), scope + (closed ? afterDayLabel(today.label) : AFTER_LABEL),
    isNum(today.after_charges) ? today.after_charges : null, {help: whose + TRADES_KPI_HELP.after, closed, change: afterSource(today),
      reason: isNum(today.after_charges) ? undefined : today.after_charges_reason || 'Not known yet.'})] : [];
  return [
    tile(id('today'), scope + (closed ? dayLabel(today.label) : TODAY_LABEL), today.net, {help: whose + TRADES_KPI_HELP.today,
      change: dayWords(today), stale: today.word === 'stale', closed, reason: isNum(today.net) ? undefined : today.help || 'Not known yet.'}),
    ...m2m,
    ...after,
    // T-4013: the service says which position is not known and what of it (its price, or its fills)
    // T-4309 item 7: this one is from the entry price, the M2M tiles are the day's move from the last close
    tile(id('open'), `${scope}Open P&L`, today.open, {help: whose + TRADES_KPI_HELP.open, closed, change: isNum(today.open) ? 'since entry' : undefined,
      reason: isNum(today.open) ? undefined : today.open_reason || 'A position has no price yet.'}),
    tile(id('week'), `${scope}Net this week`, week.net, {help: whose + TRADES_KPI_HELP.week, change: tradesWords(week), closed,
      reason: isNum(week.net) ? undefined : week.help || 'Not known yet.'}),
  ];
}

/** T-4013 (live 19 Nov: three tiles "Not available" for 12+ minutes, the reason only in their tooltips): what of
 *  today's figures is not known and why, one line per account, for the page itself (the list shows them under the plan
 *  line). The words are the service's; nothing is worked out here. [] when every figure of today is known. */
export function unknownToday(part: Served | null | undefined): string[] {
  if (!part || part.state === 'unreadable') return [];
  const blocks: Served[] = Array.isArray(part.accounts) ? part.accounts : [part];
  const named = blocks.length > 1;
  return blocks.flatMap((block: Served) => {
    const today = block.today || {};
    if (today.is_today === false) return [];
    const missing = [isNum(today.net) ? '' : 'Net P&L from entry', !('m2m' in today) || isNum(today.after_charges) ? '' : 'Today after charges',
      isNum(today.open) ? '' : 'Open P&L'].filter(Boolean);
    if (!missing.length) return [];
    const why = today.open_reason || (isNum(today.net) ? '' : today.help) || today.after_charges_reason || 'not read yet';
    const who = named && block.account?.label ? `${block.account.label}: ` : '';
    const names = missing.length > 1 ? `${missing.slice(0, -1).join(', ')} and ${missing[missing.length - 1]} are` : `${missing[0]} is`;
    return [`${who}${names} not known yet: ${String(why).replace(/\.$/, '')}.`];
  });
}

/** T-4309 item 2 (live review 20 Nov: "Net P&L from entry +41,748", "Kite M2M +46,750" and "After charges +42,931" at the top with only
 *  the last one explained): the one-line bridge between the two day figures that differ, on the page. The service's two figures
 *  are not summed or worked out again here; the line says by how much they differ and why (a position carried over from an earlier
 *  day counts from its entry price in the first and from the last close in the second). [] when today is not shown, a figure is
 *  not known, or they agree to the rupee. */
export function dayBridge(part: Served | null | undefined): string[] {
  if (!part || part.state === 'unreadable') return [];
  const blocks: Served[] = Array.isArray(part.accounts) ? part.accounts : [part];
  const named = blocks.length > 1;
  return blocks.flatMap((block: Served) => {
    const today = block.today || {};
    if (today.is_today === false || !isNum(today.net) || !isNum(today.after_charges)) return [];
    const gap = today.net - today.after_charges;
    if (Math.abs(gap) < 1) return [];
    const who = named && block.account?.label ? `${block.account.label}: ` : '';
    return [`${who}Net P&L from entry ${kpiMoney(today.net, {sign: true})} is ${kpiMoney(Math.abs(gap))} ${gap > 0 ? 'more' : 'less'} than After charges ${kpiMoney(today.after_charges, {sign: true})}: `
      + 'a position carried over from an earlier day counts from its entry price in the first and from the last close in the second.'];
  });
}
