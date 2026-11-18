// T-1405 slice c: the ONE equality used by memoised cards and rows (React.memo comparators). Two values are the same
// when they hold the same plain data: plain objects and arrays compare key by key (a poll that rebuilds unchanged
// rows gives new objects with equal content), everything else (functions, React elements, Dates, class instances) by
// identity. `skip` names top-level keys left out (e.g. a KPI's `detail` element, rebuilt on every render).
const plain = (v: unknown): boolean => {
  if (!v || typeof v !== 'object' || (v as {$$typeof?: unknown}).$$typeof) return false;   // $$typeof: a React element
  const proto = Object.getPrototypeOf(v);
  return proto === Object.prototype || proto === null || Array.isArray(v);
};

/**
 * @param {unknown} a
 * @param {unknown} b
 * @param {string[] | null} [skip]
 * @returns {boolean}
 */
export function sameData(a: unknown, b: unknown, skip: readonly string[] | null = null): boolean {
  if (Object.is(a, b)) return true;
  if (!plain(a) || !plain(b) || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a as object).filter((k) => !skip || !skip.includes(k));
  if (keys.length !== Object.keys(b as object).filter((k) => !skip || !skip.includes(k)).length) return false;
  return keys.every((k) => Object.prototype.hasOwnProperty.call(b, k) && sameData((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]));
}
