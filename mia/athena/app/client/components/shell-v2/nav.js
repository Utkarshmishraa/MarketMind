// T-394.1 navigation by job (docs/designs/T-394-app-shell.md section 2, user-approved v1, with the trader/UX review's
// must-fix 4 "no page lost"). Every route the current shell links (components/AppShell.jsx PRIMARY_GROUPS + MORE_ITEMS)
// is linked here too; /fno, /signals and /analysis keep their routes and names (open user question 5).
// "Orchestrator" keeps its label: the rename to "Desk" is open user question 1.
import {AIAD_URL} from '../../lib/aiad';

export const BRAND = 'MarketMind';

export const PRIMARY = [
  {id: 'trade', label: 'Trade', items: [
    {href: '/orchestrator', label: 'Orchestrator', key: 'd'},
    {href: '/personal-trades', label: 'Personal trades', key: 't'},
  ]},
  {id: 'market', label: 'Market', items: [
    {href: '/market-insight', label: 'Market insight', key: 'i'},
    {href: '/dashboard', label: 'Dashboard', key: 'h'},
    {href: '/chart', label: 'Live chart', key: 'c'},
    {href: '/news', label: 'News', key: 'n'},
  ]},
];

// More is a disclosure (a button + a list of links), not role="menu" (review must-fix 7).
export const MORE = [
  {id: 'review', label: 'Review', items: [
    {href: '/portfolio', label: 'Portfolio'},
    {href: '/backtesting', label: 'Research lab'},
  ]},
  {id: 'setup', label: 'Set-up', items: [
    {href: '/session', label: 'Session and checks'},
    {href: '/settings', label: 'Settings'},
  ]},
  {id: 'system', label: 'System', items: [
    {href: '/system', label: 'System links'},
    {href: '/batches', label: 'Batch jobs'},
    // T-387: the embedded original Insight UI stays reachable for side-by-side comparison with the native page.
    {href: '/insight', label: 'Insight original (comparison)'},
    {href: '/development', label: 'Development', localOnly: true},
    {href: '/ux-designs', label: 'UX designs', localOnly: true},
    // AIAD is not offered over home Wi-Fi (T-231), only on this PC.
    {href: AIAD_URL, label: 'AIAD ↗', external: true, localOnly: true},
  ]},
];

// Pages reached outside the bar (links, redirects). Names only, so the strip can name them; routes are untouched.
export const OTHER_PAGES = {
  '/': 'Dashboard', '/audit': 'Audit', '/ledger-maintenance': 'Ledger maintenance', '/fno': 'F&O', '/signals': 'Signals',
  '/analysis': 'Analysis', '/chat': 'Chat', '/kite-callback': 'Kite login',
};

// Phone bottom bar (T-394.7): Desk (the Orchestrator page) · Trades · Insight · More (a sheet with every More item).
export const PHONE_BAR = [
  {href: '/orchestrator', label: 'Desk', title: 'Orchestrator'},
  {href: '/personal-trades', label: 'Trades', title: 'Personal trades'},
  {href: '/market-insight', label: 'Insight', title: 'Market insight'},
];

/** Hide this-PC-only items unless the page is open on this PC (`local` true; null = not known yet = hidden). */
export const visibleItems = (items, local) => items.filter((item) => !item.localOnly || local === true);

export function moreSections(local) {
  return MORE.map((section) => ({...section, items: visibleItems(section.items, local)})).filter((s) => s.items.length);
}

/** Every link the v2 shell offers (primary + More), for this PC when `local` is true. */
export function allLinks(local = true) {
  return [...PRIMARY.flatMap((g) => g.items), ...moreSections(local).flatMap((s) => s.items)];
}

/** The one page name shown in the strip. */
export function pageNameV2(pathname) {
  const all = allLinks(true).filter((item) => !item.external);
  const exact = all.find((item) => item.href === pathname);
  if (exact) return exact.label;
  if (OTHER_PAGES[pathname]) return OTHER_PAGES[pathname];
  const prefix = all.find((item) => pathname && pathname.startsWith(`${item.href}/`));
  return prefix ? prefix.label : '';
}

export const isActive = (pathname, href) => pathname === href || Boolean(pathname && pathname.startsWith(`${href}/`));

/** `g` + key shortcuts: g d desk, g t trades, g i insight, g h dashboard, g c chart, g n news. */
export const SHORTCUTS = Object.fromEntries(PRIMARY.flatMap((g) => g.items).filter((i) => i.key).map((i) => [i.key, i.href]));

/** True when a key event comes from a place where the user types (shortcuts are ignored there). */
export function isTypingTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.isContentEditable);
}
