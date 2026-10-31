// T-1919: a bounded, type-ahead view of the existing read-only ticker universe.
const clean = value => typeof value === 'string' ? value.trim() : '';
const STOCK_SYMBOL = /^[A-Z0-9&.-]{1,30}$/;

export function stockChoices(body, query = '', limit = 20) {
  const items = Array.isArray(body?.items) ? body.items : [];
  const needle = clean(query).toLocaleUpperCase();
  return items.flatMap(item => {
    const symbol = clean(item?.symbol).toUpperCase();
    if (!STOCK_SYMBOL.test(symbol)) return [];
    const companyName = clean(item?.companyName || item?.name);
    if (needle && !symbol.includes(needle) && !companyName.toLocaleUpperCase().includes(needle)) return [];
    return [{symbol, companyName}];
  }).sort((a, b) => a.symbol.localeCompare(b.symbol)).slice(0, Math.max(1, Math.min(50, limit)));
}

/** T-2170 (one scroll area per page): the search list draws `shown` matches, never an inner scroll box. Returns the rows
    to draw, how many are left and how many the next "Show more" adds (both counts: layout.json chartSearch). */
export function stockResultsView(choices, shown, step) {
  const rows = Array.isArray(choices) ? choices : [];
  const visible = rows.slice(0, Math.max(1, Math.floor(Number(shown) || 1)));
  const hidden = rows.length - visible.length;
  return {visible, hidden, next: hidden > 0 ? Math.min(Math.max(1, Math.floor(Number(step) || 1)), hidden) : 0};
}
