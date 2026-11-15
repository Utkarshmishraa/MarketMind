// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): the Research addresses (T-3633). Results
// (/research), Test (/research?tab=test) and Paper (/research?tab=paper). The old tab addresses
// land on their new page and card (OLD_TABS: the card id after #). Only plain ids pass from the URL. Pure.
export const OLD_TABS = Object.freeze({
  'my-strategies': {tab: null, at: 'my-strategies'},
  'research-rules': {tab: null, at: 'research-rules'},
  'test-day': {tab: 'test', at: 'test-day'},
  'setup-test': {tab: 'test', at: 'setup'},
});
export const TABS = Object.freeze(['test', 'paper']);   // T-3633: Paper is a Research tab
export const CARD_ID = /^[a-z0-9-]{1,60}$/;
export const FAMILY_KEY = /^[A-Z0-9_]+-[A-Z]+$/;

/** The new address of an old tab's address (with its plain ?card=), or null for a current address. */
export function oldTabHome(params = {}) {
  const old = OLD_TABS[String(params.tab || '')];
  if (!old) return null;
  const query = new URLSearchParams();
  if (old.tab) query.set('tab', old.tab);
  if (CARD_ID.test(String(params.card || ''))) query.set('card', params.card);
  const q = query.toString();
  return `/research${q ? `?${q}` : ''}#${old.at}`;
}

/** The page's props from its address: {tab, family, card}, each null unless in its plain form. */
export function backtestProps(params = {}) {
  return {tab: TABS.includes(String(params.tab || '')) ? params.tab : null,
    family: FAMILY_KEY.test(String(params.family || '')) ? params.family : null,
    card: CARD_ID.test(String(params.card || '')) ? params.card : null};
}

/** The named setup's rerun address (the Test page with its settings loaded). */
export const tuneHref = id => `/research?tab=test&card=${encodeURIComponent(id)}#setup`;
