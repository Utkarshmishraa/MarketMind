// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// A-12 (T-343): the ONE time format of the client: 24-hour IST ("15:25", "5 Oct, 15:25"), never 12-hour am/pm and never
// the browser's locale or time zone. Every component imports from here instead of calling toLocale*String itself.
import {dateFormat, formatDate} from './ui-core/intl-cache.js';

const TZ = 'Asia/Kolkata';
const toDate = value => (value instanceof Date ? value : new Date(value));
const valid = date => Number.isFinite(date.getTime());
// T-1928: kept formatters (lib/ui-core/intl-cache.js; same text as toLocaleString, without a new formatter per call)
const fmt = (date, options) => formatDate(date, 'en-GB', {timeZone: TZ, hourCycle: 'h23', ...options});

// "15:25" (or "15:25:35")
export function istClock(value, seconds = false) {
  if (value === null || value === undefined || value === '') return '';
  const date = toDate(value);
  return valid(date) ? fmt(date, {hour: '2-digit', minute: '2-digit', ...(seconds ? {second: '2-digit'} : {})}) : '';
}

/** "15:25 IST" (the System pages' time label); '' for a missing or invalid value. */
export function istClockLabel(value) {
  const clock = istClock(value);
  return clock ? `${clock} IST` : '';
}

// "5 Oct" (IST calendar date)
export function istDate(value) {
  if (value === null || value === undefined || value === '') return '';
  const date = toDate(value);
  return valid(date) ? fmt(date, {day: 'numeric', month: 'short'}).replace(/\bSept\b/, 'Sep') : '';
}

// Stable ISO key for comparisons and date arithmetic in the IST calendar.
export function istDateKey(value) {
  if (value === null || value === undefined || value === '') return null;
  const date = toDate(value);
  if (!valid(date)) return null;
  const parts = dateFormat('en-CA', {timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit'}).formatToParts(date);
  const part = type => parts.find(item => item.type === type)?.value;
  return `${part('year')}-${part('month')}-${part('day')}`;
}

// "Wed 9 Sep" (IST calendar date with an explicit weekday for date ranges).
export function istDateWeekday(value) {
  if (value === null || value === undefined || value === '') return '';
  const date = toDate(value);
  if (!valid(date)) return '';
  return fmt(date, {weekday: 'short', day: 'numeric', month: 'short'}).replace(',', '').replace(/\bSept\b/, 'Sep');
}

// "5 Oct, 15:25" without the year (cards, lists)
export function istDateTime(value, seconds = false) {
  const day = istDate(value), clock = istClock(value, seconds);
  return day && clock ? `${day}, ${clock}` : '';
}

// F7-14: one unambiguous IST date-time ("5 Oct 2026, 17:50"), never the D/M numeric form "5/10/2026"
// that reads as 10 May to half the readers.
export function istDateTimeLong(value, seconds = false) {
  const date = toDate(value);
  if (!valid(date)) return '';
  return fmt(date, {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', ...(seconds ? {second: '2-digit'} : {})});
}

/** Age labels: "45 s", "2 min", "1 h 57 min"; after 24 h, the source's IST date. */
export function ageLabel(seconds, now = Date.now()) {
  if (!Number.isFinite(seconds) || !Number.isFinite(now)) return '';
  // T-1524: whole units floored, the same rule as lib/ui-core/age.js (89 s is "1 min", never rounded up to "2 min")
  const s = clampAge(Math.floor(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s >= 86400) return istDate(now - s * 1000);
  const hours = Math.floor(s / 3600), minutes = Math.floor((s % 3600) / 60);
  return minutes ? `${hours} h ${minutes} min` : `${hours} h`;
}

// "refreshed 15 s ago" / "refreshed 3 min ago"; after 24 h the source's IST date is shown.
export function refreshedAgo(stamp, now = Date.now()) {
  const at = stamp instanceof Date ? stamp.getTime() : Number(stamp);
  if (!Number.isFinite(at) || at <= 0) return '';
  const signed = (now - at) / 1000;
  const s = clampAge(Math.round(signed));
  if (signed < 0) return 'refreshed 0 s ago';
  return `refreshed ${ageLabel(s, now)}${s < 86400 ? ' ago' : ''}`;
}

// FT-32: the one stamp used on cards and headers: "5 Oct 2026, 17:50 IST". Empty for a missing or invalid value.
export function istStamp(value, seconds = false) {
  const text = istDateTimeLong(value, seconds);
  return text ? `${text} IST` : '';
}

// Signed source age stays available for explaining clock skew even when the displayed age is clamped.
export function sourceClockSkewTitle(seconds) {
  return Number.isFinite(seconds) && seconds < 0
    ? `source clock ahead of this PC by ${Math.ceil(-seconds)} s` : undefined;
}

// lightweight-charts time-axis labels in IST (the axis shows UTC unless told otherwise; the crosshair was already IST).
// Moved here from the dead lib/chartIndicators.js (T-954). tickType: 0 year, 1 month, 2 day, else time of day.
export function istTickFormatter(time, tickType) {
  const d = new Date(Number(time) * 1000);
  if (!valid(d)) return '';
  if (tickType === 0) return fmt(d, {year: 'numeric'});
  if (tickType === 1) return fmt(d, {month: 'short'});
  if (tickType === 2) return istDate(d);
  return istClock(d);
}

/** The one display-age clamp. Missing/invalid ages stay unknown, never zero. */
export function clampAge(seconds) {
  return Number.isFinite(seconds) ? Math.max(0, seconds) : null;
}
/** Whole seconds from an ISO stamp to `now` (ms), clamped at 0; null when the stamp is unreadable. */
export function ageSeconds(stamp, now) {
  const t = Date.parse(stamp);
  if (!Number.isFinite(t)) return null;
  return clampAge(Math.floor((now - t) / 1000));
}
/** An age in seconds as text (ageLabel), 'age unknown' when it is not a number. */
export const ageText = (seconds, now = Date.now()) => seconds !== null && seconds !== undefined && seconds !== '' && typeof seconds !== 'boolean'
  && Number.isFinite(Number(seconds)) ? ageLabel(Number(seconds), Number(now)) : 'age unknown';
export function ageReading(seconds) {
  const title = sourceClockSkewTitle(seconds);
  return {seconds: clampAge(seconds), ...(title ? {title} : {})};
}
export function timestampAge(stamp, now = Date.now()) {
  const at = stamp === null || stamp === undefined || stamp === '' ? NaN : new Date(stamp).getTime();
  return ageReading(Number.isFinite(at) && Number.isFinite(now) ? (now - at) / 1000 : NaN);
}

// UI refinement X9 (review of 16 Nov 2026: ISO dates on 10+ screens: "2026-11-13", "expiry 2026-11-17", "SESSION
// 2026-11-11", "refreshed 2026-11-07"): the ONE day format of every screen, "Fri 13 Nov". A bare 'YYYY-MM-DD' (a
// session day) is read as that IST calendar day, never shifted by the browser's zone. The guard SCREEN_GUARD
// (lib/plain-words.js) fails a page model whose text still carries an ISO date.
const DAY_KEY = /^(\d{4})-(\d{2})-(\d{2})$/;
const asDay = value => (typeof value === 'string' && DAY_KEY.test(value.trim()) ? `${value.trim()}T12:00:00+05:30` : value);
/** "Fri 13 Nov" for a session day ('2026-11-13'), a stamp or epoch ms; '' when unreadable. */
export function dayWords(value) {
  return istDateWeekday(asDay(value));
}
/** "1–16 Nov" (one month), "28 Oct – 3 Nov" (two), "13 Nov" (one day); '' when either end is unreadable. */
export function dayRange(from, to) {
  const a = istDate(asDay(from)), b = istDate(asDay(to));
  if (!a || !b) return '';
  if (a === b) return a;
  const [da, ma] = a.split(' '), [db, mb] = b.split(' ');
  return ma === mb ? `${da}–${db} ${mb}` : `${a} – ${b}`;
}
/** A served sentence with every ISO day ('2026-11-13'; a stamp '2026-11-13T15:30:00Z' keeps only its day) as "Fri 13 Nov". */
export function isoDaysInWords(text) {
  if (typeof text !== 'string') return text;
  return text.replace(/\b(\d{4}-\d{2}-\d{2})(?:T[\d:.]+(?:Z|[+-]\d{2}:?\d{2})?)?/g, (m, day) => dayWords(day) || m);
}
