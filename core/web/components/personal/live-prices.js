// Live position prices for Personal trades (user, 8 Oct 2026: "position prices were not updating properly and lagging
// a lot"). The Tracker's GET /api/trades/personal/prices gives each open position's price from the Kite stream tick
// or, when the stream is down, the REST positions snapshot, with its one state word (price_state), its age, the
// P&L at that price (the Tracker's one formula) and the quote state. Read every 1 s while a position is open
// (hooks/usePersonalTrades.ts, paused while the tab is hidden). Display only: nothing here decides, sizes or places anything.
import {sourceClockSkewTitle, clampAge, istClock} from '@/lib/ist-format';
import priceWords from '@/lib/position-price-word.js';
import {durationText} from '@/lib/ui-core/age.js';   // T-2507 C: the one age format (whole units floored)

const {LIVE_WORD_MAX_S, trackerPriceWord} = priceWords;
export {LIVE_WORD_MAX_S, trackerPriceWord};

export const LIVE_PRICES_MS = 1000;
const num = v => typeof v === 'number' && Number.isFinite(v);

export function hasOpenPosition(body) {
  return (body?.items || []).some(p => p && String(p.status || 'OPEN').toUpperCase() === 'OPEN' && Number(p.quantity));
}


/** The price word of one open position: the Tracker's state word; in session the server's `stale` flag wins (STALE with
 *  its age), and a price that is not live carries its age. The Tracker's full label (source, time, reason) is the title. */
export function positionPriceStatus(position, quote, now = Date.now()) {
  const block = position?.price && typeof position.price === 'object' ? position.price : {};
  const word = trackerPriceWord(position, now);
  const label = String(position?.price_label || block.label || '');
  const at = Date.parse(position?.price_at || block.price_at || '');
  const raw = Number.isFinite(at) && Number.isFinite(now) ? (now - at) / 1000 : null;
  const age = raw === null ? null : clampAge(Math.floor(raw));
  const title = [label, raw === null ? '' : sourceClockSkewTitle(raw)].filter(Boolean).join(' · ') || undefined;
  const withTitle = out => (title ? {...out, title} : out);
  if (word === 'market closed' || quote?.state === 'MARKET_CLOSED') {
    // owner 5 Nov 03:08: a stream tick's time is when it traded; a REST snapshot's time is when it was READ (options do
    // not trade at night), so it is never called the last price time
    const source = String(position?.price_source || block.source || '');
    const when = !Number.isFinite(at) ? 'time unknown' : /^KITE_WS_TICK/.test(source) ? `traded ${istClock(at)}` : `read ${istClock(at)}`;
    return withTitle({text: `market closed · ${when}`, delayed: false, closed: true});
  }
  const stale = typeof position?.price_stale === 'boolean' ? position.price_stale : block.stale === true;   // the newest answer wins
  const old = age === null ? 'age unknown' : `${durationText(age)} old`;
  if (stale) return withTitle({text: `STALE · ${old}`, delayed: true, stale: true});
  if (word === 'live') return withTitle({text: 'live', delayed: false});
  if (word === 'last trade') return withTitle({text: `last trade · ${old}`, delayed: false});
  return withTitle({text: word ? `${word} · ${old}` : 'price state not reported', delayed: true});
}

/** The positions body with each OPEN row's ltp / P&L replaced by the live price (only when the live body is newer); each
 *  merged row keeps when this tab received that answer (price_answered_at), so its 'live' word can lapse. */
export function mergeLivePrices(body, live) {
  if (!body || !live || !Array.isArray(live.items) || !live.items.length) return body;
  const byId = new Map(live.items.filter(p => p && p.id != null).map(p => [String(p.id), p]));
  const items = (body.items || []).map(p => {
    const l = p && String(p.status || 'OPEN').toUpperCase() === 'OPEN' ? byId.get(String(p.id)) : null;
    if (!l || !num(l.ltp)) return p;
    const out = {...p, ltp: l.ltp, price_source: l.source, price_at: l.price_at, price_delayed: Boolean(l.delayed),
      price_stale: l.stale === true, price_label: l.price_label || null, price_state: l.price_state || null,
      price_answered_at: num(live.receivedAt) ? live.receivedAt : null};
    if (num(l.pnl)) { out.pnl = l.pnl; out.unrealised = l.unrealised; out.open_pnl = l.pnl; }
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
