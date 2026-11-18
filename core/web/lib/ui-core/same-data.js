// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// T-1405 slice c: the ONE equality used by memoised cards and rows (React.memo comparators). Two values are the same
// when they hold the same plain data: plain objects and arrays compare key by key (a poll that rebuilds unchanged
// rows gives new objects with equal content), everything else (functions, React elements, Dates, class instances) by
// identity. `skip` names top-level keys left out (e.g. a KPI's `detail` element, rebuilt on every render).
const plain = (v) => {
  if (!v || typeof v !== 'object' || v.$$typeof) return false;   // $$typeof: a React element
  const proto = Object.getPrototypeOf(v);
  return proto === Object.prototype || proto === null || Array.isArray(v);
};

/**
 * @param {unknown} a
 * @param {unknown} b
 * @param {string[] | null} [skip]
 * @returns {boolean}
 */
export function sameData(a, b, skip = null) {
  if (Object.is(a, b)) return true;
  if (!plain(a) || !plain(b) || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a).filter((k) => !skip || !skip.includes(k));
  if (keys.length !== Object.keys(b).filter((k) => !skip || !skip.includes(k)).length) return false;
  return keys.every((k) => Object.prototype.hasOwnProperty.call(b, k) && sameData(a[k], b[k]));
}
