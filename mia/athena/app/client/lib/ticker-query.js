export function readFocusedTicker(search = '') {
  return (new URLSearchParams(search).get('q') || '').trim().toUpperCase();
}

export function updateFocusedTickerHref(currentHref, value) {
  const url = new URL(currentHref);
  const normalized = String(value || '').trim();
  if (normalized) url.searchParams.set('q', normalized);
  else url.searchParams.delete('q');
  return `${url.pathname}${url.search}${url.hash}`;
}
