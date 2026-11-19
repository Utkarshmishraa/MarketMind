// T-1399 (T-1394 section 2, T-1361 section 1.2; owner froze the layout 22 Oct ~20:50): the ONE navigation. Nine pages in
// the header, each with its own tabs after a divider. T-3633 (owner 15 Nov 2026): Home, Ideas, Trades, Option chain,
// Charts, News, Research, AI and System; Holdings is Trades > Holdings, Paper is Research > Paper, the Development board
// is a System tab. The old page routes are deleted (no redirect, no alias).
import {PAGE_NAMES} from '../../lib/page-names';
import {LAYOUT} from '../../lib/ui-layout.js';

/** The nine pages, in header order. `key` = the `g` + key shortcut; `match` = the routes that belong to the page.
 * T-2117 (owner 28-29 Oct): the menu is compact: an `icon` (components/ui/Icon) and the short `label`; the long
 * description `desc` is only the link's tooltip, never text in the menu. */
export const PAGES = Object.freeze([
  {id: 'home', href: '/home', label: PAGE_NAMES['/home'], key: 'h', match: ['/home', '/'], icon: 'grid',
    desc: 'Home: the market, your day and what needs you now'},
  {id: 'ideas', href: '/ideas', label: PAGE_NAMES['/ideas'], key: 'i', match: ['/ideas'], icon: 'bolt',
    desc: 'Ideas: trade ideas ready to take and ideas to watch'},
  {id: 'trades', href: '/trades', label: PAGE_NAMES['/trades'], key: 't', match: ['/trades'], icon: 'trades',
    desc: 'Trades: your open trades, stops, history and holdings'},
  {id: 'option-chain', href: '/option-chain', label: PAGE_NAMES['/option-chain'], key: 'o', match: ['/option-chain'], icon: 'layers',
    desc: 'Option chain: NIFTY and BANKNIFTY option chain facts'},
  {id: 'charts', href: '/charts', label: PAGE_NAMES['/charts'], key: 'c', match: ['/charts'], icon: 'pulse',
    desc: 'Charts: one contract or index chart with its levels'},
  {id: 'news', href: '/news', label: PAGE_NAMES['/news'], key: 'n', match: ['/news', '/ai/news'], icon: 'news',
    desc: 'News: India and world market stories'},
  {id: 'research', href: '/research', label: PAGE_NAMES['/research'], key: 'r', match: ['/research'], icon: 'play',
    desc: 'Research: idea types, my strategies, research rules, paper results and replays'},
  // T-3409 (owner 12 Nov 2026 21:05: "AI should be a separate page not inside system")
  {id: 'ai', href: '/ai', label: PAGE_NAMES['/ai'], key: 'a', match: ['/ai'], icon: 'info',
    desc: 'AI: is the local AI ready, how fast it answers, what it has read, its record and its settings'},
  {id: 'system', href: '/system', label: PAGE_NAMES['/system'], key: 's', match: ['/system', '/development', '/kite-callback', '/settings', '/logs'], icon: 'settings',
    desc: 'System: ready to trade, services, Kite and accounts, strategies, settings, storage and logs'},
]);

// Each page's tabs (short labels so the header fits at 1366). `href` may carry a query (a view of the same route);
// `localOnly` = only on this PC (the Development board). A page with fewer than two tabs shows none.
export const PAGE_TABS = Object.freeze({
  // T-1402 (spec 6.3 / 6.4): Trades Open · History · Strategies · Holdings (T-3633: Today is named Open).
  // owner 10 Nov 2026 (the old page's places): History holds Performance and the journal again
  // T-3527 (owner 14 Nov 2026): Strategies, your legs grouped with their payoff, Greeks, stress and margin
  trades: [{href: '/trades', label: 'Open'}, {href: '/trades?tab=history', label: 'History', title: 'Performance, journal and import'},
    // owner 19 Nov 2026: every idea the system raised in a day, with what happened afterwards, checked after the close
    {href: '/trades?tab=day', label: 'Day review', title: 'Every idea of the day: alerted or not, what happened afterwards, which worked and which failed'},
    {href: '/trades?tab=strategies', label: 'Strategies', title: 'Your legs grouped as strategies: payoff at expiry, Greeks, stress and margin'},
    {href: '/trades?tab=holdings', label: 'Holdings', title: 'Your Kite holdings'}],
  // T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): three Research tabs. Results (what wins, your
  // setups, idea types, research rules), Test (run a recorded day, test a setup, the named setups) and Paper. The old
  // tab addresses redirect to their new home (app/research/page.jsx).
  research: [{href: '/research', label: 'Results', title: 'What wins now, your setups, every idea type and the research rules, graded after costs'},
    {href: '/research?tab=test', label: 'Test', title: 'Run a recorded day, or change a setup and rerun it on recorded ideas · your alerts stay as they are'},
    {href: '/research?tab=paper', label: 'Paper'},
    // UI refinement section 19 (review of 16 Nov 2026): the new research pages are tabs (45 characters with these,
    // within header.tabChars); each says "Being built" until its page lands (components/ui/BeingBuilt)
    {href: '/research?tab=simulations', label: 'Simulations', title: 'Simulation results: modelled outcomes (being built)'},
    {href: '/research?tab=jump-risk', label: 'Jump risk', title: 'Jumps, opening gaps and volatility per index and F&O stock. Measured from past day bars.'},
    {href: '/research?tab=companies', label: 'Companies', title: 'Company results, orders and documents. Each figure with its source.'},
    {href: '/research?tab=coverage', label: 'Coverage', title: 'Which idea kinds alerted under which market condition, and the gaps that could be tested now. Counted from recorded sessions.'}],
  news: [{href: '/news', label: 'India', title: 'Stories about Indian markets'}, {href: '/news?tab=world', label: 'World', title: 'Global stories'},
    {href: '/news?tab=insights', label: 'Insights', title: 'Market mood of each index and your names, news by class, extracted facts'},
    {href: '/news?tab=drishti', label: 'Drishti', title: 'Drishti news labels against later returns, per company, newest items. Stored data, 0 credits'}],   // T-4119
  // T-3409 (owner 12 Nov 2026: "consolidate the System pages"): three System pages, not seven tabs
  // (components/system/system-tabs.jsx); the old tab addresses land on their new page and card, AI is its own page
  system: [
    {href: '/system', label: 'Health', title: 'Can you trade, every service, data age, slow pages, tonight’s jobs, the stores and backups'},
    {href: '/system?view=kite', label: 'Kite and accounts', title: 'Kite login for each account, the key and secret, API use, broker accounts'},
    {href: '/system?view=setup', label: 'Settings', title: 'The options lane’s strategies and scenarios, every setting and switch'},
    {href: '/logs', label: 'Logs', title: 'Every service’s log lines in one place: incidents and errors first'},   // T-3414
    {href: '/development', label: 'Dev board', localOnly: true, title: 'Development board (this PC only)'},
  ],
});

const routeOf = (href) => String(href || '').split(/[?#]/)[0];
const queryOf = (href) => { const i = String(href || '').indexOf('?'); return i < 0 ? '' : String(href).slice(i + 1); };

// owner 16 Nov 2026 ("remove tailscale restriction of any sort from all pages except System"; Trades opened the same
// evening): a tester (a Tailscale login that is not the owner's; lib/host-guard.mjs accessRole) sees every page and tab
// except System (its Logs, Development board, Kite login and settings addresses too). middleware.js refuses it and every
// tester write; the header shows the rest.
const TESTER_HIDDEN_PAGE_IDS = Object.freeze(['system']);

/** True when a tester may open this page: any route outside System (a route outside the nine too). */
export const testerPageAllowed = (pathname) => !TESTER_HIDDEN_PAGE_IDS.includes(pageFor(pathname)?.id);

/** The header pages for a role: everything for the owner, all but System for a tester; the AI page is left
 *  out while the owner's T-1082 demo switch hides AI (lib/ai-visibility.ts). */
export const pagesFor = (role, aiHidden = false) => (role === 'tester' ? PAGES.filter((p) => !TESTER_HIDDEN_PAGE_IDS.includes(p.id)) : PAGES)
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
  const params = new URLSearchParams(String(search || queryOf(pathname)).replace(/^\?/, ''));   // T-3633: or the href's own query (/trades?tab=holdings)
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

/** The one page name (the header highlights it; the browser tab title uses it): "Trades · Holdings", "System · Settings". */
export function pageNameFor(pathname, search = '') {
  const page = pageFor(pathname);
  if (!page) return routeOf(pathname) === '/kite-callback' ? 'Kite login' : '';
  const tabs = pageTabs(pathname, search, true);
  const active = tabs.find((t) => t.active);
  return active && active !== tabs[0] ? `${page.label} · ${active.label}` : page.label;
}

// T-1011: titles use the same page name as navigation and initial server metadata.
export const documentTitleFor = (pathname, search = '') => pageNameFor(pathname, search);

/** The server metadata of a route (T-1011: the first title equals the hydrated one, tabs included: "System · Settings"). */
export function routeMetadata(pathname, search = '') {
  const name = pageNameFor(pathname, search);
  return {title: name ? `${name} · MarketMind` : 'MarketMind'};
}

/** `g` + key shortcuts: g h Home, g i Ideas, g t Trades, g o Option chain, g c Charts, g n News, g r Research, g a AI, g s System. */
export const SHORTCUTS = Object.freeze(Object.fromEntries(PAGES.map((p) => [p.key, p.href])));

/** True when a key event comes from a place where the user types (shortcuts are ignored there). */
export function isTypingTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.isContentEditable);
}
