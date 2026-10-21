/** Show option open interest and its change as lakh units, independent of magnitude. */
export function formatOiLakh(value, { sign = false } = {}) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const prefix = sign && value > 0 ? '+' : '';
  return `${prefix}${(value / 100_000).toFixed(2)}`;
}
