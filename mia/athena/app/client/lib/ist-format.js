// A-12 (T-343): the ONE time format of the client: 24-hour IST ("15:25", "5 Oct, 15:25"), never 12-hour am/pm and never
// the browser's locale or time zone. Every component imports from here instead of calling toLocale*String itself.
const TZ = 'Asia/Kolkata';
const toDate = value => (value instanceof Date ? value : new Date(value));
const valid = date => Number.isFinite(date.getTime());
const fmt = (date, options) => date.toLocaleString('en-GB', {timeZone: TZ, hourCycle: 'h23', ...options});

// "15:25" (or "15:25:35")
export function istClock(value, seconds = false) {
  if (value === null || value === undefined || value === '') return '';
  const date = toDate(value);
  return valid(date) ? fmt(date, {hour: '2-digit', minute: '2-digit', ...(seconds ? {second: '2-digit'} : {})}) : '';
}

// "5 Oct" (IST calendar date)
export function istDate(value) {
  if (value === null || value === undefined || value === '') return '';
  const date = toDate(value);
  return valid(date) ? fmt(date, {day: 'numeric', month: 'short'}) : '';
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

// FT-32: the one stamp used on cards and headers: "5 Oct 2026, 17:50 IST". Empty for a missing or invalid value.
export function istStamp(value, seconds = false) {
  const text = istDateTimeLong(value, seconds);
  return text ? `${text} IST` : '';
}
