// Live position prices for Personal trades v2 (user, 8 Oct 2026: "position prices were not updating properly and lagging
// a lot"). The Tracker's GET /api/tracker/personal/prices gives each open position's price from the Kite stream tick
// (source KITE_WS_TICK) or, when the stream is down, the REST positions snapshot labelled delayed; with its age, the
// P&L at that price (the Tracker's one formula) and the quote state. Read every 1 s while a position is open (usePoll
// pauses hidden tabs). Display only: nothing here decides, sizes or places anything.
import {sourceClockSkewTitle, clampAge} from '@/lib/ist-format';
import {trackerBaseUrl} from '@/lib/backend-transport';

export const LIVE_PRICES_MS = 1000;
const num = v => typeof v === 'number' && Number.isFinite(v);

export async function loadLivePrices(fetcher = fetch) {
  const res = await fetcher(`${trackerBaseUrl()}/api/tracker/personal/prices`, {headers: {Accept: 'application/json'}, cache: 'no-store'});
  if (!res.ok) throw new Error(`Trade Tracker prices HTTP ${res.status}`);
  const body = await res.json();
  return {...body, receivedAt: Date.now()};
}

export function hasOpenPosition(body) {
  return (body?.items || []).some(p => p && String(p.status || 'OPEN').toUpperCase() === 'OPEN' && Number(p.quantity));
}

/** A position price is live only when the payload identifies its Kite stream tick and the stream is connected. */
export function positionPriceStatus(position, quote, now = Date.now()) {
  const source = position?.price_source;
  const tickSource = source === 'KITE_WS_TICK' || source === 'KITE_WS_TICK_LAST';
  const at = Date.parse(position?.price_at || '');
  if (quote?.stream?.connected === true && tickSource && Number.isFinite(at)) {
    const age = Number.isFinite(now) ? clampAge(Math.floor((now - at) / 1000)) : null;
    if (age !== null) {
      const title = sourceClockSkewTitle((now - at) / 1000);
      return {text: `last exchange update ${age} s ago · stream live`, delayed: false, ...(title ? {title} : {})};
    }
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
    const out = {...p, ltp: l.ltp, price_source: l.source, price_at: l.price_at, price_delayed: Boolean(l.delayed)};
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
  const label = q.state === 'MARKET_CLOSED' ? 'market closed · last price at close' : (q.label || (delayed ? 'delayed' : 'live'));
  return {delayed, stale: q.state === 'STALE', ...(title ? {title} : {}), text: `Prices: ${label}${num(age) && q.state !== 'MARKET_CLOSED' ? ` · ${age === 0 ? '0' : age < 10 ? age.toFixed(1) : Math.round(age)} s` : ''}`};
}
