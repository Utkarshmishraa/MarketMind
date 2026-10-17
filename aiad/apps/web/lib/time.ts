const IST = "Asia/Kolkata";

function date(value: string | Date | null | undefined): Date | null {
  if (value == null || value === "") return null;
  const parsed = value instanceof Date ? value : new Date(value);
  return Number.isFinite(parsed.getTime()) ? parsed : null;
}

/** A complete, unambiguous timestamp for AIAD pages, always in Indian Standard Time. */
export function istStamp(value: string | Date | null | undefined): string {
  const parsed = date(value);
  if (!parsed) return "";
  return `${new Intl.DateTimeFormat("en-GB", {
    timeZone: IST,
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(parsed)} IST`;
}

/** A clock time for the status footer, always in Indian Standard Time. */
export function istClock(value: string | Date | null | undefined): string {
  const parsed = date(value);
  if (!parsed) return "";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: IST,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(parsed);
}
