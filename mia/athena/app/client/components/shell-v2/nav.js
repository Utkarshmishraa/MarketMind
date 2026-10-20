// T-394.1 navigation by job (docs/designs/T-394-app-shell.md section 2, user-approved v1, with the trader/UX review's
// must-fix 4 "no page lost"). Every route the old shell links (components/AppShell.jsx PRIMARY_GROUPS + MORE_ITEMS)
// is linked here too. User, 8 Oct: the Orchestrator tab is named "Desk"; /fno, /signals and /analysis (no page) are
// removed and redirect to the Dashboard (next.config.js).
import {PAGE_NAMES} from '../../lib/page-names';
import {AIAD_URL} from '../../lib/aiad';

export const BRAND = 'MarketMind';

// T-983: the top bar contains the nine primary page tabs; remaining pages stay linked in the footer.
export const HOME = {href: '/dashboard', label: PAGE_NAMES['/dashboard'], key: 'h'};
export const NAV = [
  {href: '/orchestrator', label: PAGE_NAMES['/orchestrator'], key: 'd'},
  {href: '/personal-trades', label: PAGE_NAMES['/personal-trades'], key: 't'},
  {href: '/market-insight', label: PAGE_NAMES['/market-insight'], key: 'i'},
  {href: '/chart', label: PAGE_NAMES['/chart'], key: 'c'},
  {href: '/news', label: PAGE_NAMES['/news'], key: 'n'},
  {href: '/portfolio', label: 'Portfolio'},
  {href: '/backtesting', label: PAGE_NAMES['/backtesting']},
  {href: '/system', label: PAGE_NAMES['/system']},
  {href: '/development', label: PAGE_NAMES['/development'], short: 'Dev board', localOnly: true},   // T-1141: room for the top-bar status
  // AIAD uses a separate local service port that is not exposed by the app's Tailscale Serve entry point.
  {href: AIAD_URL, label: 'AI & Data (AIAD) ↗', short: 'AIAD ↗', external: true, localOnly: true},
];

// Pages reached outside the bar (links, redirects). Names only, so the strip can name them; routes are untouched.
export const OTHER_PAGES = {
  '/': 'Dashboard', '/audit': 'Audit', '/ledger-maintenance': 'Ledger maintenance',
  '/chat': 'Chat', '/kite-callback': 'Kite login', '/paper-ledger': 'Paper ledger',
};

// T-983: only these nine high-use pages appear in the top bar; remaining pages stay reachable as footer links.
export const TAB_HREFS = new Set([
  HOME.href, '/orchestrator', '/personal-trades', '/market-insight', '/chart', '/news', '/backtesting', '/system', '/development',
]);

/** Hide this-PC-only items unless the page is open on this PC (`local` true; null = not known yet = hidden). */
export const visibleItems = (items, local) => items.filter((item) => !item.localOnly || local === true);

/** The bar's items for this viewer (this-PC-only items hidden off this PC). */
export const navItems = (local) => visibleItems(NAV, local);

export const pageTabItems = (local = true) => [HOME, ...navItems(local).filter((item) => TAB_HREFS.has(item.href))];
export const footerItems = (local = true) => navItems(local).filter((item) => !TAB_HREFS.has(item.href));
export const pageMenuItems = (local = true) => [HOME, ...navItems(local)];

/** Every link the v2 shell offers (the logo's Dashboard + the bar), for this PC when `local` is true. */
export function allLinks(local = true) {
  return [HOME, ...navItems(local)];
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

// T-1011: titles use the same page name as navigation and initial server metadata.
export function documentTitleV2(pathname) {
  if (pathname === '/insight') return PAGE_NAMES['/market-insight'];
  return pageNameV2(pathname);
}

/** True when a bar item names the page (highlighted), so the strip need not repeat the name on wide screens. */
export const namedInNav = (pathname, local = true) => pageTabItems(local).some((item) => !item.external && isActive(pathname, item.href));

export const isActive = (pathname, href) => pathname === href || Boolean(pathname && pathname.startsWith(`${href}/`));

/** `g` + key shortcuts: g d desk, g t trades, g i insight, g h dashboard, g c chart, g n news. */
export const SHORTCUTS = Object.fromEntries([HOME, ...NAV].filter((i) => i.key).map((i) => [i.key, i.href]));

/** True when a key event comes from a place where the user types (shortcuts are ignored there). */
export function isTypingTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.isContentEditable);
}
