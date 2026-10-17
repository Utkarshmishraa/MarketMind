import {istClock as formatIstClock, istDateKey} from '@/lib/ist-format';

// F7-14: how many calendar days of candles the Live chart asks for. Before this the chart always asked for the base
// window first and, when it came back empty (weekend, holiday, before the first candle of the day), a second time
// with a wider one: two fetches on every such load. Now the likely-empty case goes straight to the wide window.
export const DAYS_FOR_INTERVAL = {minute: 1, '3minute': 1, '5minute': 2, '15minute': 5, '30minute': 7, '60minute': 10, day: 60};
const MAX_DAYS = 60;   // the chart-data API accepts 1..60

export function widerWindow(base) { return Math.min(MAX_DAYS, base * 3 + 4); }

// IST weekday (0 = Sunday) and minutes since midnight of an instant.
function istClockParts(now) {
  const day = istDateKey(now);
  const clock = formatIstClock(now);
  if (!day || !clock) return {weekday: NaN, minutes: NaN};
  const [year, month, date] = day.split('-').map(Number);
  const [hour, minute] = clock.split(':').map(Number);
  return {weekday: new Date(Date.UTC(year, month - 1, date)).getUTCDay(), minutes: hour * 60 + minute};
}

export function chartWindows(interval, now = new Date()) {
  const base = DAYS_FOR_INTERVAL[interval] || 2, wide = widerWindow(base);
  if (wide === base) return [base];
  const {weekday, minutes} = istClockParts(now);
  const noCandlesToday = weekday === 0 || weekday === 6 || minutes < 9 * 60 + 20;   // exchange holidays still fall back to wide
  return noCandlesToday ? [wide] : [base, wide];
}
