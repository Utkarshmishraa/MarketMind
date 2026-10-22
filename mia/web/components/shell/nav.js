// T-394.1 navigation by job (docs/designs/T-394-app-shell.md section 2, user-approved v1, with the trader/UX review's
// must-fix 4 "no page lost"). Every route the old shell links (its PRIMARY_GROUPS + MORE_ITEMS, removed by T-1198)
// is linked here too. User, 8 Oct: the Orchestrator tab is named "Desk"; /fno, /signals and /analysis (no page) are
// removed and redirect to the Dashboard (next.config.js).
import {PAGE_NAMES} from '../../lib/page-names';

// T-983: the top bar contains the nine primary page tabs; remaining pages stay linked in the footer.
export const HOME = {href: '/dashboard', label: PAGE_NAMES['/dashboard'], key: 'h'};
export const NAV = [
  {href: '/orchestrator', label: PAGE_NAMES['/orchestrator'], key: 'd'},
  {href: '/personal-trades', label: PAGE_NAMES['/personal-trades'], key: 't'},
  {href: '/market-insight', label: PAGE_NAMES['/market-insight'], key: 'i'},
  {href: '/chart', label: PAGE_NAMES['/chart'], key: 'c'},
  {href: '/ai', label: PAGE_NAMES['/ai'], key: 'a'},   // T-1217: the AI board, where the News tab was
  {href: '/portfolio', label: 'Portfolio'},
  {href: '/backtesting', label: PAGE_NAMES['/backtesting']},
  {href: '/paper-ledger', label: 'Paper ledger', footerOnly: true},
  {href: '/system', label: PAGE_NAMES['/system']},
  {href: '/development', label: PAGE_NAMES['/development'], short: 'Dev board', localOnly: true},   // T-1141: room for the top-bar status
  // T-1217 / T-1223 (owner 22 Oct): the AI admin board opens inside the app (no separate AIAD page); News moved out of
  // the trading tabs to sit with AI (it reaches the footer and g n). The footer's "AI & Data" link opens the board too.
  {href: '/ai/news', label: PAGE_NAMES['/ai/news'], key: 'n'},
  {href: '/ai', label: 'AI & Data', footerOnly: true},
];

// Pages reached outside the bar (links, redirects). Names only, so the strip can name them; routes are untouched.
export const OTHER_PAGES = {
  '/': 'Dashboard', '/audit': 'Audit', '/ledger-maintenance': 'Ledger maintenance',
  '/chat': 'Chat', '/kite-callback': 'Kite login', '/paper-ledger': 'Paper ledger',
};

// T-983: only these nine high-use pages appear in the top bar; remaining pages stay reachable as footer links.
export const TAB_HREFS = new Set([
  HOME.href, '/orchestrator', '/personal-trades', '/market-insight', '/chart', '/ai', '/backtesting', '/system', '/development',
]);

/** Hide this-PC-only items unless the page is open on this PC (`local` true; null = not known yet = hidden). */
export const visibleItems = (items, local) => items.filter((item) => !item.localOnly || local === true);

/** The bar's items for this viewer (this-PC-only items hidden off this PC). */
export const navItems = (local) => visibleItems(NAV, local);

// A `footerOnly` item is a second footer entry for a page that also has a tab (e.g. "AI & Data" -> /ai).
const listed = (local) => navItems(local).filter((item) => !item.footerOnly);
export const pageTabItems = (local = true) => [HOME, ...listed(local).filter((item) => TAB_HREFS.has(item.href))];
export const footerItems = (local = true) => navItems(local).filter((item) => item.footerOnly || !TAB_HREFS.has(item.href));
export const pageMenuItems = (local = true) => [HOME, ...listed(local)];

/** Every link the shell offers (the logo's Dashboard + the bar), for this PC when `local` is true. */
export function allLinks(local = true) {
  return [HOME, ...listed(local)];
}

/** The one page name shown in the strip. */
export function pageNameFor(pathname) {
  const all = allLinks(true).filter((item) => !item.external);
  const exact = all.find((item) => item.href === pathname);
  if (exact) return exact.label;
  if (OTHER_PAGES[pathname]) return OTHER_PAGES[pathname];
  const prefix = all.find((item) => pathname && pathname.startsWith(`${item.href}/`));
  return prefix ? prefix.label : '';
}

// T-1011: titles use the same page name as navigation and initial server metadata.
export function documentTitleFor(pathname) {
  if (pathname === '/insight') return PAGE_NAMES['/market-insight'];
  return pageNameFor(pathname);
}

/** True when a bar item names the page (highlighted), so the strip need not repeat the name on wide screens. */
export const namedInNav = (pathname, local = true) => pageTabItems(local).some((item) => !item.external && isActive(pathname, item.href));

export const isActive = (pathname, href) => pathname === href || Boolean(pathname && pathname.startsWith(`${href}/`));

/** `g` + key shortcuts: g d desk, g t trades, g i insight, g h dashboard, g c chart, g a AI, g n news. */
export const SHORTCUTS = Object.fromEntries([HOME, ...NAV].filter((i) => i.key).map((i) => [i.key, i.href]));

/** True when a key event comes from a place where the user types (shortcuts are ignored there). */
export function isTypingTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.isContentEditable);
}
