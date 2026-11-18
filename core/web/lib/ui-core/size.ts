// T-2603 / T-1516: the ONE size format (disk stores, service memory). Pure ES module, formatting only.
//   sizeText(bytes): "1.4 GB", "85.8 MB", "90 MB", "175 MB", "12 KB" (three figures at most, so a KPI value never cuts off);
//   {sign: true} puts "+" or the true minus sign "−" in front ("+31.0 MB", "−1.2 GB"). Not a number -> "—".
import {MINUS, NO_VALUE} from './money.js';

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const unitText = (v: number, unit: string): string => `${v >= 100 ? Math.round(v) : v.toFixed(1).replace(/\.0$/, '')} ${unit}`;

export function sizeText(bytes: unknown, {sign = false}: {sign?: boolean} = {}): string {
  const n = num(bytes);
  if (n === null) return NO_VALUE;
  const abs = Math.abs(n);
  const lead = sign ? (n < 0 ? MINUS : '+') : n < 0 ? '-' : '';
  if (abs >= 2 ** 30) return lead + unitText(abs / 2 ** 30, 'GB');
  if (abs >= 2 ** 20) return lead + unitText(abs / 2 ** 20, 'MB');
  if (abs >= 2 ** 10) return `${lead}${Math.round(abs / 2 ** 10)} KB`;
  return `${lead}${Math.round(abs)} B`;
}

/** Megabytes (docker stats) in the same format: 463 -> "463 MB", 4096 -> "4 GB". */
export const sizeFromMb = (mb: unknown, opts?: {sign?: boolean}): string => (num(mb) === null ? NO_VALUE : sizeText((mb as number) * 2 ** 20, opts));
