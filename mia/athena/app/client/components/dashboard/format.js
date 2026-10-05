import {istClock, istDate, istDateTime as istDateTimeShort} from '@/lib/ist-format';

export const isNum = value => value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value));

export function price(value, digits = 2) {
  return isNum(value) && Number(value) > 0 ? Number(value).toLocaleString('en-IN', {maximumFractionDigits: digits}) : '—';
}

export function pct(value, digits = 2) {
  if (!isNum(value)) return '—';
  const n = Number(value);
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}%`;
}

// A-12: all clock/date text comes from lib/ist-format (24-hour IST).
export const istTime = value => { const t = istClock(value); return t ? `${t} IST` : ''; };
export const istDateTime = value => { const t = istDateTimeShort(value); return t ? `${t} IST` : ''; };
// "5 Oct" (IST calendar date of an instant).
export const istDay = value => istDate(value);

// IST calendar date key (YYYY-MM-DD) and minutes since IST midnight, for session comparisons.
export function istParts(value) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return null;
  const ist = new Date(date.getTime() + 5.5 * 3600 * 1000);
  return {date: ist.toISOString().slice(0, 10), minutes: ist.getUTCHours() * 60 + ist.getUTCMinutes()};
}

const SECTOR_SHORT = {
  'Financial Services': 'Financials', 'Information Technology': 'IT', 'Oil Gas & Consumable Fuels': 'Oil & Gas',
  'Fast Moving Consumer Goods': 'FMCG', 'Automobile and Auto Components': 'Auto', 'Telecommunication': 'Telecom',
  'Construction Materials': 'Cement', 'Metals & Mining': 'Metals', 'Consumer Durables': 'Durables',
  'Capital Goods': 'Cap goods', 'Consumer Services': 'Cons. services',
};
export const shortSector = name => SECTOR_SHORT[name] || name;

export function istShort(value) {
  const time = istClock(value);
  if (!time) return '';
  const day = d => d.toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'});
  return day(new Date(value)) === day(new Date()) ? time : `${istDate(value)} ${time}`;
}

export const direction = value => (!isNum(value) ? 'flat' : Number(value) > 0 ? 'up' : Number(value) < 0 ? 'down' : 'flat');

// Movement colour only — never a recommendation. Saturates at ±3%, which covers most large-cap sessions.
export function heatColor(change, stale) {
  if (!isNum(change)) return undefined;
  const n = Number(change);
  const strength = Math.min(Math.abs(n) / 3, 1);
  const alpha = (0.16 + strength * 0.62) * (stale ? 0.55 : 1);
  return n === 0 ? `rgba(140, 150, 135, ${0.18 * (stale ? 0.55 : 1)})`
    : n > 0 ? `rgba(38, 166, 103, ${alpha.toFixed(3)})` : `rgba(222, 72, 66, ${alpha.toFixed(3)})`;
}
