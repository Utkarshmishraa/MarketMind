// Live position prices for Personal trades (user, 8 Oct 2026: "position prices were not updating properly and lagging
// a lot"). The Tracker's GET /api/tracker/personal/prices gives each open position's price from the Kite stream tick
// (source KITE_WS_TICK) or, when the stream is down, the REST positions snapshot labelled delayed; with its age, the
// P&L at that price (the Tracker's one formula) and the quote state. Read every 1 s while a position is open
// (hooks/usePersonalTrades.ts, paused while the tab is hidden). Display only: nothing here decides, sizes or places anything.
import {sourceClockSkewTitle, clampAge, istClock} from '@/lib/ist-format';

export const LIVE_PRICES_MS = 1000;
const num = v => typeof v === 'number' && Number.isFinite(v);

export function hasOpenPosition(body) {
  return (body?.items || []).some(p => p && String(p.status || 'OPEN').toUpperCase() === 'OPEN' && Number(p.quantity));
}

const ageWords = s => (s < 120 ? `${s} s` : s < 7200 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`);

/** The price word of one open position, from the Tracker's own price block (live_ticks.position_price):
 *  Closed-market fix, 23 Oct night (live 23 Oct: both tick sources said "stream live" while the stream was connected, even for a tick the stream
 *  no longer vouches for). After the close: "last price HH:MM (market closed)". In session: the server's `stale` flag
 *  wins (STALE with its age); KITE_WS_TICK_OLD is delayed with its age and the server's reason; KITE_WS_TICK_LAST is the
 *  stream's last trade (no trade since); only a fresh KITE_WS_TICK on a connected stream says "stream live". */
export function positionPriceStatus(position, quote, now = Date.now()) {
  const block = position?.price && typeof position.price === 'object' ? position.price : {};
  const source = position?.price_source || block.source;
  const label = String(position?.price_label || block.label || '');
  const at = Date.parse(position?.price_at || block.price_at || '');
  const raw = Number.isFinite(at) && Number.isFinite(now) ? (now - at) / 1000 : null;
  const age = raw === null ? null : clampAge(Math.floor(raw));
  const title = raw === null ? undefined : sourceClockSkewTitle(raw);
  const withTitle = out => (title ? {...out, title} : out);
  if (quote?.state === 'MARKET_CLOSED' || /\(market closed\)/.test(label)) {
    return {text: `last price ${Number.isFinite(at) ? istClock(at) : 'time unknown'} (market closed)`, delayed: false, closed: true};
  }
  const stale = typeof position?.price_stale === 'boolean' ? position.price_stale : block.stale === true;   // the newest answer wins
  const why = (/\(([^()]*)\)\s*$/.exec(label) || [])[1] || '';
  if (source === 'KITE_WS_TICK_OLD') {
    return withTitle({text: `delayed · last stream tick ${age === null ? 'age unknown' : `${ageWords(age)} old`}${why ? ` (${why})` : ''}`, delayed: true, stale});
  }
  if (stale) return withTitle({text: `STALE · ${age === null ? 'age unknown' : `${ageWords(age)} old`}`, delayed: true, stale: true});
  if (quote?.stream?.connected === true && age !== null && source === 'KITE_WS_TICK') {
    return withTitle({text: `last exchange update ${age} s ago · stream live`, delayed: false});
  }
  if (quote?.stream?.connected === true && age !== null && source === 'KITE_WS_TICK_LAST') {
    return withTitle({text: `last trade ${ageWords(age)} ago · no trade since`, delayed: false});
  }
  return {text: 'delayed', delayed: true};
}

/** The positions body with each OPEN row's ltp / P&L replaced by the live price (only when the live body is newer). */
export function mergeLivePrices(body, live) {
  if (!body || !live || !Array.isArray(live.items) || !live.items.length) return body;
  const byId = new Map(live.items.filter(p => p && p.id != null).map(p => [String(p.id), p]));
  const items = (body.items || []).map(p => {
    const l = p && String(p.status || 'OPEN').toUpperCase() === 'OPEN' ? byId.get(String(p.id)) : null;
    if (!l || !num(l.ltp)) return p;
    const out = {...p, ltp: l.ltp, price_source: l.source, price_at: l.price_at, price_delayed: Boolean(l.delayed),
      price_stale: l.stale === true, price_label: l.price_label || null};
    if (num(l.pnl)) { out.pnl = l.pnl; out.unrealised = l.unrealised; }
    if (num(l.leg_pnl)) out.leg_pnl = l.leg_pnl;
    return out;
  });
  return {...body, items, quote: live.quote || body.quote};
}

/** One honest line: live (Kite stream) or delayed (REST snapshot), with an age that counts up between reads. */
export function livePriceLine(live, now = Date.now()) {
  if (!live || !Array.isArray(live.items) || !live.items.length) return null;
  const q = live.quote || {};
  const elapsed = num(live.receivedAt) ? clampAge((now - live.receivedAt) / 1000) : 0;
  const ages = live.items.map(p => p.age_seconds).filter(num);
  const signedAge = ages.length ? Math.max(...ages) + elapsed : null;
  const age = signedAge === null ? null : clampAge(signedAge);
  const title = sourceClockSkewTitle(signedAge);
  const delayed = q.state === 'MARKET_CLOSED' ? false : live.items.some(p => p.delayed) || q.delayed === true;
  // Closed-market fix: a position price the Tracker calls stale (price.stale) makes the strip STALE, whatever the stream's own label
  const itemStale = q.state !== 'MARKET_CLOSED' && live.items.some(p => p.stale === true);
  const label = q.state === 'MARKET_CLOSED' ? 'market closed · last price at close' : itemStale ? 'STALE · a position price is not current' : (q.label || (delayed ? 'delayed' : 'live'));
  return {delayed: delayed || itemStale, stale: q.state === 'STALE' || itemStale, ...(title ? {title} : {}), text: `Prices: ${label}${num(age) && q.state !== 'MARKET_CLOSED' ? ` · ${age === 0 ? '0' : age < 10 ? age.toFixed(1) : Math.round(age)} s` : ''}`};
}
