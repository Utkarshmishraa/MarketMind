// Owner 16 Nov 2026 ("On the Home page we have no option to select other indices; the only selector is on the heatmap
// card"): the ONE index choice of the Home page, pure (tests/home-index-16-nov.test.jsx). One switcher in the page's top
// band (ChoiceChips) over every recorded index of the one index list (lib/indices.js, generated lib/index-list.js) and
// "All"; every index-specific card follows it (the heatmap reads it and has no selector of its own, "Every index" draws
// the chosen index expanded first). Remembered per viewer (localStorage, try/catch) and carried in the URL (?index=), so
// a link opens the same view; an unknown ?index= falls back to the default. Charts and Option chain open on it.
import {INDEX_LIST, indexEntry, kiteQuoteName} from '@/lib/indices';

export const HOME_INDEX_KEY = 'mm.home.index';
export const HOME_INDEX_DEFAULT = 'NIFTY';
export const ALL = 'ALL';
/** The broadest member list the heatmap shows for "All" (the catalogue's own sector map). */
export const ALL_HEAT = 'NSE:NIFTY 500';

/** The switcher's choices: "All", then every recorded index in list order. */
export function homeIndexChoices() {
  return [{id: ALL, label: 'All', title: 'Every index: the heatmap shows the NIFTY 500 companies'},
    ...INDEX_LIST.map(i => ({id: i.symbol, label: i.label, title: `${i.label}: the cards of this page follow it`}))];
}

/** A known choice (an index root or "All"), else null. */
export function knownIndex(value) {
  const v = String(value ?? '').trim().toUpperCase();
  if (!v) return null;
  if (v === ALL) return ALL;
  return indexEntry(v)?.symbol || null;
}

/** The choice in force: the URL's ?index= first, then this viewer's stored choice, else the default. */
export function resolveHomeIndex(search = '', stored = null) {
  let fromUrl = null;
  try { fromUrl = new URLSearchParams(search || '').get('index'); } catch { fromUrl = null; }
  return knownIndex(fromUrl) || knownIndex(stored) || HOME_INDEX_DEFAULT;
}

export function readHomeIndex(storage) {
  try { return storage?.getItem(HOME_INDEX_KEY) || null; } catch { return null; }
}
export function writeHomeIndex(storage, value) {
  try { storage?.setItem(HOME_INDEX_KEY, value); } catch { /* the choice lasts this visit */ }
}

/** The URL search with ?index= set to the choice (other parameters kept). */
export function searchWithIndex(search, value) {
  const q = new URLSearchParams(search || '');
  q.set('index', value);
  return `?${q.toString()}`;
}

/** The heatmap's member list for a choice: the index's Kite quote name ('NSE:NIFTY 50'), or NIFTY 500 for "All". */
export function heatProvider(value) {
  if (value === ALL) return ALL_HEAT;
  const i = indexEntry(value);
  return i ? kiteQuoteName(i) : ALL_HEAT;
}

/** Where Charts and Option chain open for a choice ("All" opens them on the default index). */
export function indexLinks(value) {
  const i = indexEntry(value === ALL ? HOME_INDEX_DEFAULT : value);
  if (!i) return [];
  return [{href: `/charts?symbol=${encodeURIComponent(i.symbol)}`, label: `${i.label} chart`},
    ...(i.chain ? [{href: `/option-chain?index=${encodeURIComponent(i.symbol)}`, label: `${i.label} option chain`}] : [])];
}
