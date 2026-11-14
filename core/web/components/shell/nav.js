// T-1399 (T-1394 section 2, T-1361 section 1.2; owner froze the layout 22 Oct ~20:50): the ONE navigation. Nine pages in
// the header, each with its own tabs after a divider (the page bar of the first draft, merged into the header). Every
// route the old bar and footer linked is reachable here: Insight is Options, Portfolio is Trades > Holdings, Paper
// ledger is Backtest > Paper, the Development board is a System tab and AI its own page (T-3409) (owner 22 Oct 19:05: "lose nothing from the
// footer"). Old routes keep working: a tab links its existing route until its page ticket (P1-P8) moves the body.
import {PAGE_NAMES} from '../../lib/page-names';
import {LAYOUT} from '../../lib/ui-layout.js';

/** The nine pages, in header order. `key` = the `g` + key shortcut; `match` = the routes that belong to the page.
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
  // T-3409 (owner 12 Nov 2026 21:05: "AI should be a separate page not inside system")
  {id: 'ai', href: '/ai', label: PAGE_NAMES['/ai'], key: 'a', match: ['/ai'], icon: 'info',
    desc: 'AI: is the local AI ready, how fast it answers, what it has read, its record and its settings'},
  {id: 'system', href: '/system', label: PAGE_NAMES['/system'], key: 's', match: ['/system', '/development', '/kite-callback', '/settings', '/logs'], icon: 'settings',
    desc: 'System: ready to trade, services, Kite and accounts, strategies, settings, storage and logs'},
]);

// Each page's tabs (short labels so the header fits at 1366). `href` may carry a query (a view of the same route);
// `localOnly` = only on this PC (the Development board). A page with fewer than two tabs shows none.
export const PAGE_TABS = Object.freeze({
  // T-1402 (spec 6.3 / 6.4): Trades Today · History · Holdings.
  // owner 10 Nov 2026 (the old page's places): History holds Performance and the journal again
  // T-3527 (owner 14 Nov 2026): Strategies, your legs grouped with their payoff, Greeks, stress and margin
  trades: [{href: '/personal-trades', label: 'Today'}, {href: '/personal-trades?tab=history', label: 'History', title: 'Performance, journal and import'},
    {href: '/personal-trades?tab=strategies', label: 'Strategies', title: 'Your legs grouped as strategies: payoff at expiry, Greeks, stress and margin'},
    {href: '/portfolio', label: 'Holdings'}],
  // T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): three Backtest pages, not six. Results (what wins,
  // your setups, idea types, research rules), Test (run a recorded day, test a setup, the named setups) and Paper (its
  // own page). The old tab addresses redirect to their new home (app/backtesting/page.jsx).
  backtest: [{href: '/backtesting', label: 'Results', title: 'What wins now, your setups, every idea type and the research rules, graded after costs'},
    {href: '/backtesting?tab=test', label: 'Test', title: 'Run a recorded day, or change a setup and rerun it on recorded ideas · your alerts stay as they are'},
    {href: '/paper-ledger', label: 'Paper'}],
  news: [{href: '/news', label: 'India', title: 'Stories about Indian markets'}, {href: '/news?tab=world', label: 'World', title: 'Global stories'}],
  // T-3409 (owner 12 Nov 2026: "consolidate the System pages"): three System pages, not seven tabs
  // (components/system/system-tabs.jsx); the old tab addresses land on their new page and card, AI is its own page
  system: [
    {href: '/system', label: 'Health', title: 'Can you trade, every service, data age, slow pages and tonight’s jobs'},
    {href: '/system?view=kite', label: 'Kite and accounts', title: 'Kite login for each account, the key and secret, API use, broker accounts'},
    {href: '/system?view=setup', label: 'Setup', title: 'The options lane’s strategies, every setting and switch, what each store holds and the backups'},
    {href: '/logs', label: 'Logs', title: 'Every service’s log lines in one place: incidents and errors first'},   // T-3414
    {href: '/development', label: 'Dev board', localOnly: true, title: 'Development board (this PC only)'},
  ],
});

const routeOf = (href) => String(href || '').split(/[?#]/)[0];
const queryOf = (href) => { const i = String(href || '').indexOf('?'); return i < 0 ? '' : String(href).slice(i + 1); };

// T-1917 (owner 25 Oct): a tester (a Tailscale login that is not the owner's; lib/host-guard.mjs accessRole) sees seven
// pages: Dashboard, Desk, Trades, Options, Charts, Backtest and AI (T-3409: its own page, /ai). Holdings and every other
// page are refused by middleware.js; the header shows only these. T-3383 (owner 14 Nov 2026: "Remove Desk for testers"):
// the Desk is trade ideas as a whole, so a tester has six pages and /orchestrator is refused like any other page.
const TESTER_PAGE_IDS = ['dashboard', 'trades', 'options', 'charts', 'backtest', 'ai'];
const TESTER_HIDDEN_ROUTES = ['/portfolio'];
const TESTER_ROUTES = PAGES.filter((p) => TESTER_PAGE_IDS.includes(p.id)).flatMap((p) => p.match)
  .filter((r) => !TESTER_HIDDEN_ROUTES.includes(r));

/** True when a tester may open this page (`search` = the query string, else the href's own). System only as its old AI
 *  address (/system?tab=ai), which the System page redirects to /ai. */
export function testerPageAllowed(pathname, search = '') {
  const route = routeOf(pathname) || '/';
  if (route === '/system') return new URLSearchParams(String(search || queryOf(pathname)).replace(/^\?/, '')).get('tab') === 'ai';
  // T-3527: Trades > Strategies reads the owner's own legs (owner-only reads): never a tester's tab
  if (route === '/personal-trades' && new URLSearchParams(String(search || queryOf(pathname)).replace(/^\?/, '')).get('tab') === 'strategies') return false;
  return TESTER_ROUTES.some((r) => route === r || (r !== '/' && route.startsWith(`${r}/`)));
}

/** The header pages for a role: everything for the owner, the six for a tester; the AI page is left out while the
 *  owner's T-1082 demo switch hides AI (lib/ai-visibility.js). */
export const pagesFor = (role, aiHidden = false) => (role === 'tester' ? PAGES.filter((p) => TESTER_PAGE_IDS.includes(p.id)) : PAGES)
  .filter((p) => !(aiHidden && p.id === 'ai'));

/** The page a route belongs to (null for a route outside the nine, e.g. /ui-fixture). */
export function pageFor(pathname) {
  const route = routeOf(pathname);
  if (route === '/') return PAGES[0];
  // the longest matching route wins (/ai/news is News, /ai is AI)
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
export function pageTabs(pathname, search = '', local = true) {
  const page = pageFor(pathname);
  const tabs = (page && PAGE_TABS[page.id] || []).filter((t) => !t.localOnly || local === true);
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

/** The one page name (the header highlights it; the browser tab title uses it): "Trades · Holdings", "System · Setup". */
export function pageNameFor(pathname, search = '') {
  const page = pageFor(pathname);
  if (!page) return routeOf(pathname) === '/kite-callback' ? 'Kite login' : '';
  const tabs = pageTabs(pathname, search, true);
  const active = tabs.find((t) => t.active);
  return active && active !== tabs[0] ? `${page.label} · ${active.label}` : page.label;
}

// T-1011: titles use the same page name as navigation and initial server metadata.
export const documentTitleFor = (pathname, search = '') => pageNameFor(pathname, search);

/** The server metadata of a route (T-1011: the first title equals the hydrated one, tabs included: "System · Setup"). */
export function routeMetadata(pathname, search = '') {
  const name = pageNameFor(pathname, search);
  return {title: name ? `${name} · MarketMind` : 'MarketMind'};
}

/** `g` + key shortcuts: g h Dashboard, g d Desk, g t Trades, g i Options, g c Charts, g n News, g b Backtest, g a AI, g s System. */
export const SHORTCUTS = Object.freeze(Object.fromEntries(PAGES.map((p) => [p.key, p.href])));

/** True when a key event comes from a place where the user types (shortcuts are ignored there). */
export function isTypingTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.isContentEditable);
}
