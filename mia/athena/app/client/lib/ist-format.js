// F7-14: one unambiguous IST date-time format ("5 Oct 2026, 03:25 pm"), never the D/M numeric form "5/10/2026"
// that reads as 10 May to half the readers.
export const IST_DATE_TIME = {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'};
export function istDateTimeLong(value, seconds = false) {
  const date = value instanceof Date ? value : new Date(value);
  if (!Number.isFinite(date.getTime())) return '';
  return date.toLocaleString('en-IN', seconds ? {...IST_DATE_TIME, second: '2-digit'} : IST_DATE_TIME);
}

// FT-32: the one stamp used on cards and headers: "5 Oct 2026, 05:50 pm IST". Empty for a missing or invalid value.
export function istStamp(value, seconds = false) {
  const text = istDateTimeLong(value, seconds);
  return text ? `${text} IST` : '';
}
