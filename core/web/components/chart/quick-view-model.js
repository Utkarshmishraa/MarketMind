// T-1475 (owner 23 Oct 21:20: "when we get a contract details we always have to jump to chart page to see the details...
// see how we can fix this user experience"): the pure view model of the ONE Contract quick view (ContractQuickView.jsx),
// opened from Trades, Holdings, Options, the Alert box, News and the framed Desk. No DOM, no network: the hook
// (hooks/useContractQuickView.js) hands it the reads it already shares with the pages (Tracker positions with their
// `price` and `level_sources` blocks, the shell's alerts feed, the ideas list, the 5-minute candle history), and every
// rule here is unit-tested (tests/t1475-contract-quick-view.test.js). Read-only research display: nothing here places,
// changes or suggests an order.
import {fixed} from '@/lib/ui-core/money.js';   // T-2507: the one price format (was chart/model.js fmtPrice)
import {ideaIsLive, ideaLevelsFor} from '@/lib/chart-history';
import {ageChip} from '@/lib/ui-core/age.js';
import {isoText} from '@/lib/ui-core/fact-format.js';
import {istDateKey, istDateWeekday} from '@/lib/ist-format.js';
import { contractLabel, HISTORY_EXCHANGES } from './model';
import { tradeLines } from './trade-marks';
import {positionPriceStatus} from '../personal/live-prices';

import {num, str, toMs} from './quick-contract';

/** "Open full chart": the Charts page on that symbol (a Tracker leg opens on the leg itself, with its fills and levels). */
export function chartHref(c) {
  if (!c) return '/chart';
  if (c.positionId) return `/chart?trade=${encodeURIComponent(c.positionId)}`;
  const q = new URLSearchParams({symbol: c.symbol});
  if (c.exchange && HISTORY_EXCHANGES.includes(c.exchange) && c.exchange !== 'NSE') q.set('exchange', c.exchange);
  return `/chart?${q.toString()}`;
}

/** The Tracker leg this is: by id, else the OPEN leg on that exact contract (newest first), else a closed one. */
export function findPosition(items, c) {
  const list = Array.isArray(items) ? items : [];
  if (!c) return null;
  if (c.positionId) { const hit = list.find(p => String(p?.id) === c.positionId); if (hit) return hit; }
  const same = list.filter(p => str(p?.tradingsymbol).toUpperCase() === c.symbol && (!c.exchange || !p.exchange || str(p.exchange).toUpperCase() === c.exchange));
  const byTime = (a, b) => String(b.opened_at || '').localeCompare(String(a.opened_at || ''));
  return same.filter(p => p.status === 'OPEN').sort(byTime)[0] || same.sort(byTime)[0] || null;
}

/** The shell alerts feed's (view=alerts) active row and queue item of this contract: the link to an idea, the liquidity verdict. */
export function findMonitor(feed, c, position) {
  if (!feed || !c) return {row: null, queue: null};
  const pid = c.positionId || (position ? String(position.id) : null);
  const rows = Array.isArray(feed.active) ? feed.active : [];
  const row = rows.find(r => pid && String(r?.position_id ?? r?.key) === pid) || rows.find(r => str(r?.tradingsymbol).toUpperCase() === c.symbol) || null;
  const items = Array.isArray(feed.queue?.items) ? feed.queue.items : [];
  const queue = items.find(i => [i?.contract?.tradingsymbol, i?.payload?.contract?.tradingsymbol, i?.tradingsymbol].some(s => str(s).toUpperCase() === c.symbol)) || null;
  return {row, queue};
}

/** The MIA idea behind this contract: the linked one (Tracker idea_link, the monitor's link, the opener's id), else a live idea on it. */
export function findIdea(ideas, c, position, monitorRow) {
  const list = Array.isArray(ideas) ? ideas : [];
  if (!c) return null;
  const id = c.ideaId || position?.idea_link?.idea_id || monitorRow?.link?.idea_id || null;
  if (id) { const hit = list.find(i => String(i?.idea_id ?? i?.id) === String(id)); if (hit) return hit; }
  const live = list.filter(ideaIsLive);
  return live.find(i => str(i?.contract?.tradingsymbol || i?.tradingsymbol).toUpperCase() === c.symbol)
    || live.find(i => i?.kind !== 'OPTION' && str(i?.symbol).toUpperCase() === c.symbol) || null;
}

/**
 * The last price and where it came from, best first: the Tracker's one price block of your leg (T-1327: the price the
 * Desk and Trades show), a Kite stream tick for this contract, the opener's own snapshot (the option chain), the close
 * of the last 5-minute candle. {value, source, at (ms) | null}.
 */
export function quickLtp({position, tick, facts, lastCandle, historySource, closed = false, nowMs}) {
  const block = position?.status === 'OPEN' && position?.price && num(position.price.ltp) !== null ? position.price : null;
  // T-1720: the Tracker's one state word and its age, the same words as on Trades (live-prices.js positionPriceStatus:
  // 'live' only while fresh, batch 2 review #2); the Tracker's full label is the title
  if (block) {
    const status = positionPriceStatus(position, null, nowMs ?? Date.now());
    return {value: num(block.ltp), source: `Your trade · ${status.text}`, title: status.title, at: toMs(block.price_at)};
  }
  // T-1510 (live: "9.30 live · Kite stream · Closed · 17:07"): a stream price after the close is the last price, never "live"
  if (tick && num(tick.ltp) !== null) return {value: num(tick.ltp), source: closed ? 'last price · Kite stream' : 'live · Kite stream', at: Number.isFinite(tick.at) ? tick.at * 1000 : null};
  if (facts && facts.ltp !== null && facts.ltp !== undefined) return {value: facts.ltp, source: facts.ltpSource || 'snapshot', at: facts.ltpAt ?? null};
  if (lastCandle && num(lastCandle.close) !== null) {
    return {value: num(lastCandle.close), source: `last 5-minute candle close · ${historySource || 'candle history'}`, at: (lastCandle.time + 300) * 1000};
  }
  return {value: null, source: 'no price yet', at: null};
}

/** T-1445: the price's freshness words. No ticking timer: nothing while fresh, "STALE · N min" only when stale.
 *  T-2864 (live 5 Nov 09:09: the price showed no age at all): `at` says when the price was true, in the trader's clock
 *  ("09:08 IST" today, "4 Nov 15:29 IST" on an earlier day), so a price from yesterday never reads as today's. */
export function ltpFreshness(ltp, {nowMs, staleSeconds, closed = false}) {
  if (!ltp || ltp.at === null) return {chip: ltp?.value === null ? '' : 'Time unknown', state: 'unavailable', exact: '', at: ''};
  const a = ageChip({asOf: ltp.at, now: nowMs, staleAfterS: staleSeconds ?? undefined, closed});
  return {chip: a.state === 'fresh' ? '' : a.chip, state: a.state, exact: a.exact, at: isoText(new Date(ltp.at).toISOString(), nowMs)};
}

/** T-2864 (live 5 Nov pre-open: yesterday's candles were labelled "Today"): the session the shown candles belong to, in
 *  words: 'Today' when the last candle is of today's IST date, else its own day ("Wed 4 Nov"); '' with no candle. */
export function candlesSessionWords(candles, nowMs) {
  const last = Array.isArray(candles) ? candles.at(-1) : null;
  if (!last || !Number.isFinite(last.time)) return '';
  const at = last.time * 1000;
  return istDateKey(at) === istDateKey(nowMs) ? 'Today' : istDateWeekday(at);
}

const OWNER = title => (/^(YOUR|MY)\b/.test(String(title || '')) ? 'yours' : 'mia');

/**
 * The level lines, labelled exactly as on the Charts page: a Tracker leg's MIA rule stop / targets vs YOUR GTT and own
 * stop (model.tradeLines, T-1311); without a leg, the MIA idea's entry / stop / targets (chart-history.ideaLevelsFor).
 * Each line also says whose it is ('mia' | 'yours') for the legend. T-3080: an ended idea draws nothing, unless this view
 * was opened on that idea (`recordId`), where its lines say it has ended.
 */
export function quickLevels({position, idea, symbol, recordId = null}) {
  if (position) {
    const {lines, notes} = tradeLines(position, [], {basis: 'premium'});
    return {lines: lines.map(l => ({...l, owner: OWNER(l.title)})), notes};
  }
  const lines = idea ? ideaLevelsFor(symbol, [idea], {recordId}).map(l => ({...l, title: `IDEA ${l.title}`, owner: 'mia'})) : [];
  if (!idea) return {lines, notes: ['No levels: no trade of yours and no idea on this contract.']};
  return {lines, notes: lines.length || ideaIsLive(idea) ? [] : ['No levels: the idea on this contract has ended.']};
}

/** OI / IV / spread / liquidity, only those that are known (never a guessed value). */
export function quickFacts(c, queue) {
  const f = c?.facts || {};
  const out = [];
  if (f.oi !== null && f.oi !== undefined) out.push({id: 'oi', label: 'Open interest', value: `${(f.oi / 100000).toLocaleString('en-IN', {maximumFractionDigits: 2})} L`});
  if (f.iv !== null && f.iv !== undefined) out.push({id: 'iv', label: 'Model IV', value: `${f.iv.toFixed(1)}%`});
  let spread = f.spreadPct;
  if ((spread === null || spread === undefined) && f.bid > 0 && f.ask > 0 && f.ask >= f.bid) spread = ((f.ask - f.bid) / ((f.ask + f.bid) / 2)) * 100;
  if (spread !== null && spread !== undefined) {
    out.push({id: 'spread', label: 'Bid / ask spread', value: `${spread.toFixed(2)}%${f.bid > 0 && f.ask > 0 ? ` (${fixed(f.bid)} / ${fixed(f.ask)})` : ''}`});
  }
  const liq = f.liquidity || str(queue?.liquidity?.verdict) || null;
  if (liq) out.push({id: 'liquidity', label: 'Liquidity', value: liq});
  if (f.volume !== null && f.volume !== undefined) out.push({id: 'volume', label: 'Volume today', value: f.volume.toLocaleString('en-IN')});
  return out;
}

/** The linked idea and your trade, with their status in words. */
export function quickLinks({position, idea}) {
  const out = [];
  if (position) {
    const qty = Math.abs(Number(position.quantity) || 0).toLocaleString('en-IN');
    out.push({id: 'trade', kind: 'Your trade', status: position.status === 'OPEN' ? 'OPEN' : 'CLOSED',
      text: `${position.side || ''} ${qty} · ${position.status === 'OPEN' ? 'open now' : 'closed'}${num(position.avg_price) !== null ? ` · average ${fixed(position.avg_price)}` : ''}`.trim(),
      href: '/personal-trades'});
  }
  if (idea) {
    const status = str(idea.status).toUpperCase() || 'UNKNOWN';
    out.push({id: 'idea', kind: 'Idea', status, text: `${str(idea.symbol || idea.underlying)} · ${status.toLowerCase().replace(/_/g, ' ')}${idea.side ? ` · ${str(idea.side).toLowerCase()}` : ''}`,
      href: '/orchestrator'});
  }
  return out;
}

/** The whole view for one contract (pure). */
export function quickViewModel({contract, position = null, idea = null, queue = null, tick = null, candles = [], historySource = '', nowMs, staleSeconds = null, closed = false}) {
  const c = contract;
  const title = position ? contractLabel(position) : c.label;
  const ltp = quickLtp({position, tick, facts: c.facts, lastCandle: Array.isArray(candles) ? candles.at(-1) : null, historySource, closed, nowMs});
  return {
    title, symbol: c.symbol, exchange: c.exchange,
    ltp: {...ltp, text: ltp.value === null ? '—' : fixed(ltp.value), ...ltpFreshness(ltp, {nowMs, staleSeconds, closed})},
    levels: quickLevels({position, idea, symbol: c.symbol, recordId: c.ideaId ?? null}),
    facts: quickFacts(c, queue),
    links: quickLinks({position, idea}),
    session: candlesSessionWords(candles, nowMs),
    // your leg (found by id or by its symbol, e.g. from an alert) opens on the leg itself, with its fills and levels
    chartHref: chartHref(position && position.id != null ? {...c, positionId: String(position.id)} : c),
  };
}
