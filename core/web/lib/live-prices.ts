// The price word of an open position (user, 8 Oct 2026: "position prices were not updating properly and lagging a lot"):
// the Tracker's one state word for the price it serves (the Kite stream tick, or the REST positions snapshot labelled
// delayed), its age and its full label as the title. Charts and the contract quick view show it; moved here from the
// retired Trades components (owner 8 Nov 2026). Display only: nothing here decides, sizes or places anything.
import {sourceClockSkewTitle, clampAge, istClock} from '@/lib/ist-format';
import priceWords from '@/lib/position-price-word.js';
import {durationText} from '@/lib/ui-core/age.js';   // T-2507 C: the one age format (whole units floored)

const {trackerPriceWord} = priceWords;

/** The price word of one open position: the Tracker's state word; in session the server's `stale` flag wins (STALE with
 *  its age), and a price that is not live carries its age. The Tracker's full label (source, time, reason) is the title. */
type PriceBlock = {label?: unknown; price_at?: unknown; source?: unknown; stale?: unknown};
export type PricedPosition = {price?: unknown; price_label?: unknown; price_at?: unknown; price_source?: unknown; price_stale?: unknown;
  [key: string]: unknown};
export type PriceStatus = {text: string; delayed: boolean; closed?: boolean; stale?: boolean; title?: string};
export function positionPriceStatus(position: PricedPosition | null | undefined, quote?: {state?: unknown} | null, now: number = Date.now()): PriceStatus {
  const block: PriceBlock = position?.price && typeof position.price === 'object' ? (position.price as PriceBlock) : {};
  const word = trackerPriceWord(position, now);
  const label = String(position?.price_label || block.label || '');
  const at = Date.parse(String(position?.price_at || block.price_at || ''));
  const raw = Number.isFinite(at) && Number.isFinite(now) ? (now - at) / 1000 : null;
  const age = raw === null ? null : clampAge(Math.floor(raw));
  const title = [label, raw === null ? '' : sourceClockSkewTitle(raw)].filter(Boolean).join(' · ') || undefined;
  const withTitle = (out: PriceStatus): PriceStatus => (title ? {...out, title} : out);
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
