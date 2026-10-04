const INDIA_TIME_ZONE = 'Asia/Kolkata';

export function getDashboardHeaderTime(now = new Date()) {
  const hourFormatter = new Intl.DateTimeFormat('en-IN', {
    hour: 'numeric',
    hourCycle: 'h23',
    timeZone: INDIA_TIME_ZONE,
  });
  const datePartsFormatter = new Intl.DateTimeFormat('en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    timeZone: INDIA_TIME_ZONE,
  });

  const parts = hourFormatter.formatToParts(now);
  const hourText = parts.find((part) => part.type === 'hour')?.value || '0';
  const hour = Number.parseInt(hourText, 10);
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
  const dateParts = datePartsFormatter.formatToParts(now);
  const weekday = dateParts.find((part) => part.type === 'weekday')?.value || '';
  const day = dateParts.find((part) => part.type === 'day')?.value || '';
  const month = dateParts.find((part) => part.type === 'month')?.value || '';
  const year = dateParts.find((part) => part.type === 'year')?.value || '';

  return {
    greeting,
    dateStr: `${weekday}, ${day} ${month} ${year}`.trim(),
  };
}
