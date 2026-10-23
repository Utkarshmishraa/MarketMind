// T-1475 (owner 23 Oct 21:20: "when we get a contract details we always have to jump to chart page to see the details...
// see how we can fix this user experience"): the pure view model of the ONE Contract quick view (ContractQuickView.jsx),
// opened from Trades, Holdings, Options, the Alert box, News and the framed Desk. No DOM, no network: the hook
// (hooks/useContractQuickView.js) hands it the reads it already shares with the pages (Tracker positions with their
// `price` and `level_sources` blocks, the shell's alerts feed, the ideas list, the 5-minute candle history), and every
// rule here is unit-tested (tests/t1475-contract-quick-view.test.js). Read-only research display: nothing here places,
// changes or suggests an order.
import {ideaLevelsFor} from '@/lib/chart-history';
import {ageChip} from '@/lib/ui-core/age.js';
import {contractLabel, fmtPrice, HISTORY_EXCHANGES, tradeLines} from './model';

const SYMBOL = /^[A-Z0-9&_.-]{1,40}$/;
const EXCHANGES = new Set(['NSE', 'BSE', 'NFO', 'BFO', 'MCX', 'CDS']);
const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
const str = v => (typeof v === 'string' ? v.trim() : v === null || v === undefined ? '' : String(v).trim());
const toMs = v => { const t = typeof v === 'number' ? (v < 1e11 ? v * 1000 : v) : Date.parse(v || ''); return Number.isFinite(t) ? t : null; };
const TERMINAL = new Set(['CANCELLED', 'WITHDRAWN', 'EXPIRED', 'CLOSED', 'LAPSED', 'INVALIDATED', 'REJECTED', 'DONE', 'STOPPED']);

/**
 * What an opener passes (a Tracker leg, a monitor row, a chain row, a news ticker or the Desk's message), cleaned into one
 * shape; null when there is no readable symbol. Untrusted input (the Desk frame's message) passes through here too, so
 * only a plain Kite-style symbol, a known exchange and plain-text fields survive.
 */
export function quickContract(input) {
  if (!input || typeof input !== 'object') return null;
  const symbol = str(input.symbol || input.tradingsymbol).toUpperCase().replace(/^(NSE|NFO|BSE|BFO):/, '');
  if (!SYMBOL.test(symbol)) return null;
  const exchangeRaw = str(input.exchange).toUpperCase();
  // No exchange given (an alert names only the Kite symbol): a Kite F&O symbol (digits, then CE / PE / FUT) is on NFO, or
  // BFO for the BSE indices; anything else stays unknown (the candle read then sends none).
  const exchange = EXCHANGES.has(exchangeRaw) ? exchangeRaw
    : /\d.*(CE|PE|FUT)$/.test(symbol) ? (/^(SENSEX|BANKEX)/.test(symbol) ? 'BFO' : 'NFO') : null;
  const facts = input.facts && typeof input.facts === 'object' ? input.facts : {};
  const optionType = ['CE', 'PE'].includes(str(input.optionType || input.option_type).toUpperCase()) ? str(input.optionType || input.option_type).toUpperCase() : null;
  const clean = (v, n = 80) => str(v).slice(0, n) || null;
  const positionId = clean(input.positionId ?? input.position_id, 120);
  return {
    key: positionId ? `pos:${positionId}` : `${exchange || ''}:${symbol}`,
    symbol, exchange, positionId,
    ideaId: clean(input.ideaId ?? input.idea_id, 120),
    label: clean(input.label || input.display_name || input.name, 120) || symbol,
    kind: clean(input.kind, 20),
    underlying: clean(input.underlying, 40),
    strike: num(input.strike), optionType,
    expiry: /^\d{4}-\d{2}-\d{2}/.test(str(input.expiry)) ? str(input.expiry).slice(0, 10) : null,
    facts: {
      ltp: num(facts.ltp), ltpAt: toMs(facts.ltpAt), ltpSource: clean(facts.ltpSource, 80),
      oi: num(facts.oi), iv: num(facts.iv), bid: num(facts.bid), ask: num(facts.ask), spreadPct: num(facts.spreadPct),
      liquidity: clean(facts.liquidity, 40), volume: num(facts.volume),
    },
  };
}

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
  const live = list.filter(i => !TERMINAL.has(str(i?.status).toUpperCase()));
  return live.find(i => str(i?.contract?.tradingsymbol || i?.tradingsymbol).toUpperCase() === c.symbol)
    || live.find(i => i?.kind !== 'OPTION' && str(i?.symbol).toUpperCase() === c.symbol) || null;
}

/**
 * The last price and where it came from, best first: the Tracker's one price block of your leg (T-1327: the price the
 * Desk and Trades show), a Kite stream tick for this contract, the opener's own snapshot (the option chain), the close
 * of the last 5-minute candle. {value, source, at (ms) | null}.
 */
export function quickLtp({position, tick, facts, lastCandle, historySource, closed = false}) {
  const block = position?.status === 'OPEN' && position?.price && num(position.price.ltp) !== null ? position.price : null;
  if (block) return {value: num(block.ltp), source: `Your trade · ${block.label || 'Trade Tracker price'}`, at: toMs(block.price_at)};
  // T-1510 (live: "9.30 live · Kite stream · Closed · 17:07"): a stream price after the close is the last price, never "live"
  if (tick && num(tick.ltp) !== null) return {value: num(tick.ltp), source: closed ? 'last price · Kite stream' : 'live · Kite stream', at: Number.isFinite(tick.at) ? tick.at * 1000 : null};
  if (facts && facts.ltp !== null && facts.ltp !== undefined) return {value: facts.ltp, source: facts.ltpSource || 'snapshot', at: facts.ltpAt ?? null};
  if (lastCandle && num(lastCandle.close) !== null) {
    return {value: num(lastCandle.close), source: `last 5-minute candle close · ${historySource || 'candle history'}`, at: (lastCandle.time + 300) * 1000};
  }
  return {value: null, source: 'no price yet', at: null};
}

/** T-1445: the price's freshness words. No ticking timer: nothing while fresh, "STALE · N min" only when stale. */
export function ltpFreshness(ltp, {nowMs, staleSeconds, closed = false}) {
  if (!ltp || ltp.at === null) return {chip: ltp?.value === null ? '' : 'Time unknown', state: 'unavailable', exact: ''};
  const a = ageChip({asOf: ltp.at, now: nowMs, staleAfterS: staleSeconds ?? undefined, closed});
  return {chip: a.state === 'fresh' ? '' : a.chip, state: a.state, exact: a.exact};
}

const OWNER = title => (/^(YOUR|MY)\b/.test(String(title || '')) ? 'yours' : 'mia');

/**
 * The level lines, labelled exactly as on the Charts page: a Tracker leg's MIA rule stop / targets vs YOUR GTT and own
 * stop (model.tradeLines, T-1311); without a leg, the MIA idea's entry / stop / targets (chart-history.ideaLevelsFor).
 * Each line also says whose it is ('mia' | 'yours') for the legend.
 */
export function quickLevels({position, idea, symbol}) {
  if (position) {
    const {lines, notes} = tradeLines(position, [], {basis: 'premium'});
    return {lines: lines.map(l => ({...l, owner: OWNER(l.title)})), notes};
  }
  const lines = idea ? ideaLevelsFor(symbol, [idea]).map(l => ({...l, title: `MIA IDEA ${l.title}`, owner: 'mia'})) : [];
  return {lines, notes: idea ? [] : ['No levels: no trade of yours and no MIA idea on this contract.']};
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
    out.push({id: 'spread', label: 'Bid / ask spread', value: `${spread.toFixed(2)}%${f.bid > 0 && f.ask > 0 ? ` (${fmtPrice(f.bid)} / ${fmtPrice(f.ask)})` : ''}`});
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
      text: `${position.side || ''} ${qty} · ${position.status === 'OPEN' ? 'open now' : 'closed'}${num(position.avg_price) !== null ? ` · average ${fmtPrice(position.avg_price)}` : ''}`.trim(),
      href: '/personal-trades'});
  }
  if (idea) {
    const status = str(idea.status).toUpperCase() || 'UNKNOWN';
    out.push({id: 'idea', kind: 'MIA idea', status, text: `${str(idea.symbol || idea.underlying)} · ${status.toLowerCase().replace(/_/g, ' ')}${idea.side ? ` · ${str(idea.side).toLowerCase()}` : ''}`,
      href: '/orchestrator'});
  }
  return out;
}

/** The whole view for one contract (pure). */
export function quickViewModel({contract, position = null, idea = null, queue = null, tick = null, candles = [], historySource = '', nowMs, staleSeconds = null, closed = false}) {
  const c = contract;
  const title = position ? contractLabel(position) : c.label;
  const ltp = quickLtp({position, tick, facts: c.facts, lastCandle: Array.isArray(candles) ? candles.at(-1) : null, historySource, closed});
  return {
    title, symbol: c.symbol, exchange: c.exchange,
    ltp: {...ltp, text: ltp.value === null ? '—' : fmtPrice(ltp.value), ...ltpFreshness(ltp, {nowMs, staleSeconds, closed})},
    levels: quickLevels({position, idea, symbol: c.symbol}),
    facts: quickFacts(c, queue),
    links: quickLinks({position, idea}),
    // your leg (found by id or by its symbol, e.g. from an alert) opens on the leg itself, with its fills and levels
    chartHref: chartHref(position && position.id != null ? {...c, positionId: String(position.id)} : c),
  };
}
