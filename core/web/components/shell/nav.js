// T-1399 (T-1394 section 2, T-1361 section 1.2; owner froze the layout 22 Oct ~20:50): the ONE navigation. Eight pages in
// the header, each with its own tabs after a divider (the page bar of the first draft, merged into the header). Every
// route the old bar and footer linked is reachable here: Insight is Options, Portfolio is Trades > Holdings, Paper
// ledger is Backtest > Paper, AI and the Development board are System tabs (owner 22 Oct 19:05: "lose nothing from the
// footer"). Old routes keep working: a tab links its existing route until its page ticket (P1-P8) moves the body.
import {PAGE_NAMES} from '../../lib/page-names';
import {LAYOUT} from '../../lib/ui-layout.js';

/** The eight pages, in header order. `key` = the `g` + key shortcut; `match` = the routes that belong to the page.
 * T-2117 (owner 28-29 Oct): the menu is compact: an `icon` (components/ui/Icon) and the short `label`; the long
 * description `desc` is only the link's tooltip, never text in the menu. */
export const PAGES = Object.freeze([
  {id: 'dashboard', href: '/dashboard', label: PAGE_NAMES['/dashboard'], key: 'h', match: ['/dashboard', '/'], icon: 'grid',
    desc: 'Dashboard: the market, your day and what needs you now'},
  {id: 'desk', href: '/orchestrator', label: PAGE_NAMES['/orchestrator'], key: 'd', match: ['/orchestrator'], icon: 'bolt',
    desc: 'Desk: trade ideas ready to take and ideas to watch'},
  {id: 'trades', href: '/personal-trades', label: PAGE_NAMES['/personal-trades'], key: 't', match: ['/personal-trades', '/portfolio'], icon: 'trades',
    desc: 'Trades: your open trades, stops, history and holdings'},
  {id: 'options', href: '/market-insight', label: PAGE_NAMES['/market-insight'], key: 'i', match: ['/market-insight', '/insight'], icon: 'layers',
    desc: 'Options: NIFTY and BANKNIFTY option chain facts'},
  {id: 'charts', href: '/chart', label: PAGE_NAMES['/chart'], key: 'c', match: ['/chart'], icon: 'pulse',
    desc: 'Charts: one contract or index chart with its levels'},
  {id: 'news', href: '/news', label: PAGE_NAMES['/news'], key: 'n', match: ['/news', '/ai/news'], icon: 'news',
    desc: 'News: India and world market stories'},
  {id: 'backtest', href: '/backtesting', label: PAGE_NAMES['/backtesting'], key: 'b', match: ['/backtesting', '/paper-ledger'], icon: 'play',
    desc: 'Backtest: idea types, my strategies, research rules, paper results and replays'},
  {id: 'system', href: '/system', label: PAGE_NAMES['/system'], key: 's', match: ['/system', '/ai', '/development', '/kite-callback', '/settings'], icon: 'settings',
    desc: 'System: ready to trade, Kite and accounts, services and jobs, storage and settings, AI'},
]);

// Each page's tabs (short labels so the header fits at 1366). `href` may carry a query (a view of the same route);
// `localOnly` = only on this PC (the Development board). A page with fewer than two tabs shows none.
export const PAGE_TABS = Object.freeze({
  // T-1402 (spec 6.3 / 6.4): Trades Today · History · Holdings.
  // owner 10 Nov 2026 (the old page's places): History holds Performance and the journal again
  trades: [{href: '/personal-trades', label: 'Today'}, {href: '/personal-trades?tab=history', label: 'History', title: 'Performance, journal and import'},
    {href: '/portfolio', label: 'Holdings'}],
  // T-3273 (owner 8 Nov 2026, Backtest rebuild): Idea types · My strategies · Rules (research rules) · Test a day · Test a setup, and Paper
  // (its own page); 55 characters, inside LAYOUT.header.tabChars
  backtest: [{href: '/backtesting', label: 'Idea types', title: 'Each idea type graded after costs · a row opens its rules and record'},
    {href: '/backtesting?tab=my-strategies', label: 'My strategies', title: 'Your live setups, graded, with their live results'},
    {href: '/backtesting?tab=research-rules', label: 'Rules', title: 'Nightly research rules, graded against plain buying, by market type'},
    {href: '/backtesting?tab=test-day', label: 'Test a day', title: 'Run one recorded day through the real idea lanes and read the report; the Desk can open the run'},
    {href: '/backtesting?tab=setup-test', label: 'Test a setup', title: 'Change an alert setup, rerun it on recorded ideas · your alerts stay as they are'},
    {href: '/paper-ledger', label: 'Paper'}],
  news: [{href: '/news', label: 'India', title: 'Stories about Indian markets'}, {href: '/news?tab=world', label: 'World', title: 'Global stories'}],
  // the System tabs, one job each (components/system/system-tabs.jsx)
  system: [
    {href: '/system', label: 'Health', title: 'What needs you now, every service, data age, Kite login and slow pages'},
    {href: '/system?view=kite', label: 'Kite and accounts', title: 'Kite login, API use, broker accounts'},
    {href: '/system?view=jobs', label: 'Jobs', title: 'Tonight’s chain, last runs, failures and their reason, the F&O ban list'},
    {href: '/system?view=storage', label: 'Storage', title: 'What each store holds, backups, copies and disk left'},
    {href: '/system?view=settings', label: 'Settings', title: 'Every setting and the owner’s live switches'},
    {href: '/system?view=strategies', label: 'Strategies', title: 'The options lane’s scenarios, their decisions today, data health and research results'},
    {href: '/system?tab=ai', label: 'AI', title: 'Is the local AI ready and how fast it answers'},
    {href: '/development', label: 'Dev board', localOnly: true, title: 'Development board (this PC only)'},
  ],
});

const routeOf = (href) => String(href || '').split(/[?#]/)[0];
const queryOf = (href) => { const i = String(href || '').indexOf('?'); return i < 0 ? '' : String(href).slice(i + 1); };

// T-1917 (owner 25 Oct): a tester (a Tailscale login that is not the owner's; lib/host-guard.mjs accessRole) sees seven
// pages: Dashboard, Desk, Trades, Options, Charts, Backtest and AI (System › AI). Holdings and every other page are
// refused by middleware.js; the header shows only these.
const TESTER_PAGE_IDS = ['dashboard', 'desk', 'trades', 'options', 'charts', 'backtest'];
const TESTER_HIDDEN_ROUTES = ['/portfolio'];
export const TESTER_AI = Object.freeze({id: 'ai', href: '/system?tab=ai', label: 'AI', key: 'a', match: [], icon: 'info',
  desc: 'AI: is the local AI ready and how fast it answers'});
const TESTER_ROUTES = PAGES.filter((p) => TESTER_PAGE_IDS.includes(p.id)).flatMap((p) => p.match)
  .filter((r) => !TESTER_HIDDEN_ROUTES.includes(r));

/** True when a tester may open this page (`search` = the query string, else the href's own; System only as its AI tab). */
export function testerPageAllowed(pathname, search = '') {
  const route = routeOf(pathname) || '/';
  if (route === '/system') {
    const params = new URLSearchParams(String(search || queryOf(pathname)).replace(/^\?/, ''));
    return params.get('tab') === 'ai';
  }
  return TESTER_ROUTES.some((r) => route === r || (r !== '/' && route.startsWith(`${r}/`)));
}

/** The header pages for a role: everything for the owner, the seven for a tester (six while the owner's T-1082 demo
 *  switch hides AI: lib/ai-visibility.js). */
export const pagesFor = (role, aiHidden = false) => (role === 'tester'
  ? [...PAGES.filter((p) => TESTER_PAGE_IDS.includes(p.id)), ...(aiHidden ? [] : [TESTER_AI])] : PAGES);
const AI_TAB = '/system?tab=ai';

/** The page a route belongs to (null for a route outside the eight, e.g. /ui-fixture). */
export function pageFor(pathname) {
  const route = routeOf(pathname);
  if (route === '/') return PAGES[0];
  // the longest matching route wins (/ai/news is News, /ai is System)
  let best = null, len = -1;
  for (const page of PAGES) {
    for (const m of page.match) {
      if (m === '/') continue;
      if ((route === m || route.startsWith(`${m}/`)) && m.length > len) { best = page; len = m.length; }
    }
  }
  return best;
}

/** The tabs of the page `pathname` belongs to, for this viewer, with the active one marked. `search` = location.search. */
export function pageTabs(pathname, search = '', local = true, aiHidden = false) {
  const page = pageFor(pathname);
  // T-1082: the System › AI tab is not listed while the owner's demo switch hides AI
  const tabs = (page && PAGE_TABS[page.id] || []).filter((t) => (!t.localOnly || local === true) && !(aiHidden && t.href === AI_TAB));
  const route = routeOf(pathname);
  const params = new URLSearchParams(String(search || '').replace(/^\?/, ''));
  const active = tabs.find((t) => routeOf(t.href) === route && queryOf(t.href) && queryOf(t.href).split('&').every((kv) => { const [k, v] = kv.split('='); return params.get(k) === v; }))
    || tabs.find((t) => routeOf(t.href) === route && !queryOf(t.href))
    || tabs.find((t) => route.startsWith(`${routeOf(t.href)}/`));
  return tabs.map((t) => ({...t, active: t === active}));
}

/**
 * T-2574 (System's six tabs made the header 1,503 px wide at 1366): the tabs the header draws and the ones it folds into
 * its More menu. Within `budget` characters of labels (layout.json header.tabChars) it keeps the open tab, then every
 * other tab, in order, that still fits; the rest go to More. Both lists keep the page's order. -> {shown, more}
 */
const MORE_CHARS = 'More ▾'.length;   // the More button's label (components/ui/PageBar.tsx)

export function foldTabs(tabs, budget = LAYOUT.header.tabChars) {
  const list = tabs || [];
  const len = (t) => String(t.label || '').length;
  if (list.reduce((n, t) => n + len(t), 0) <= budget) return {shown: list, more: []};
  const open = list.find((t) => t.active) || null;
  const keep = new Set(open ? [open] : []);
  // MVP 028 (11 Nov: System's seventh tab wrapped the header to two rows): a folded row also draws the More button
  // ("More ▾", components/ui/PageBar.tsx), so its characters come out of the budget too
  let room = budget - MORE_CHARS - (open ? len(open) : 0);
  for (const t of list) if (t !== open && len(t) <= room) { keep.add(t); room -= len(t); }
  return {shown: list.filter((t) => keep.has(t)), more: list.filter((t) => !keep.has(t))};
}

/** The one page name (the header highlights it; the browser tab title uses it): "Trades · Holdings", "System · AI". */
export function pageNameFor(pathname, search = '') {
  const page = pageFor(pathname);
  if (!page) return routeOf(pathname) === '/kite-callback' ? 'Kite login' : '';
  const tabs = pageTabs(pathname, search, true);
  const active = tabs.find((t) => t.active);
  return active && active !== tabs[0] ? `${page.label} · ${active.label}` : page.label;
}

// T-1011: titles use the same page name as navigation and initial server metadata.
export const documentTitleFor = (pathname, search = '') => pageNameFor(pathname, search);

/** The server metadata of a route (T-1011: the first title equals the hydrated one, tabs included: "System · AI"). */
export function routeMetadata(pathname, search = '') {
  const name = pageNameFor(pathname, search);
  return {title: name ? `${name} · MarketMind` : 'MarketMind'};
}

/** `g` + key shortcuts: g h Dashboard, g d Desk, g t Trades, g i Options, g c Charts, g n News, g b Backtest, g s System, g a AI. */
export const SHORTCUTS = Object.freeze(Object.fromEntries([...PAGES.map((p) => [p.key, p.href]), ['a', '/system?tab=ai']]));

/** True when a key event comes from a place where the user types (shortcuts are ignored there). */
export function isTypingTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.isContentEditable);
}
