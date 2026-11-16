'use client';
// UI refinement RT8 (review of 16 Nov 2026: date inputs read "17-10-2026" while every other screen says "Fri 13 Nov"): the
// ONE day picker. The browser's own date field (its keyboard and calendar) with the chosen day in the app's words beside
// it ("Fri 17 Oct", lib/ui-core day format), so the day reads the same everywhere whatever the browser's locale.
// Presentation only: the value stays the 'YYYY-MM-DD' session day.
import {formatDate} from '@/lib/ui-core/intl-cache.js';

/** "Fri 17 Oct" for a session day ('2026-10-17'), '' when empty or unreadable (the IST calendar day, never shifted). */
export function dayInWords(value: string | null | undefined): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return '';
  const d = new Date(`${value}T12:00:00+05:30`);
  if (!Number.isFinite(d.getTime())) return '';
  return (formatDate as (d: Date, l: string, o: object) => string)(d, 'en-GB', {timeZone: 'Asia/Kolkata', weekday: 'short', day: 'numeric', month: 'short'})
    .replace(',', '').replace(/\bSept\b/, 'Sep');
}

export default function DayInput({label, value, min, max, onChange, ariaLabel}: {label: string; value: string; min?: string; max?: string;
  onChange: (value: string) => void; ariaLabel?: string}) {
  const words = dayInWords(value);
  return (
    <label className="ui-day-input">
      {label} <input type="date" aria-label={ariaLabel || label} value={value} min={min} max={max} onChange={(e) => onChange(e.target.value)} />
      {words ? <span className="ui-day-words" data-day-words="">{words}</span> : null}
    </label>
  );
}

export {DayInput};
