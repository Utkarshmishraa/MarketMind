// T-394.1 navigation by job (docs/designs/T-394-app-shell.md section 2, user-approved v1, with the trader/UX review's
// must-fix 4 "no page lost"). Every route the old shell links (components/AppShell.jsx PRIMARY_GROUPS + MORE_ITEMS)
// is linked here too. User, 8 Oct: the Orchestrator tab is named "Desk"; /fno, /signals and /analysis (no page) are
// removed and redirect to the Dashboard (next.config.js).
import {AIAD_URL} from '../../lib/aiad';

export const BRAND = 'MarketMind';

// T-607 (user 9 Oct): ONE flat bar, no group labels and no "More" menu: every page is a top-level item, in priority order
// (the bar keeps the first ones visible when space runs out; the rest move into an overflow list, ShellV2). `short` is
// the label shown below 1600 px (the full name stays the link's name and tooltip). The logo is the single link to the
// Dashboard (HOME), so no two header items lead to the same page.
export const HOME = {href: '/dashboard', label: 'Dashboard', key: 'h'};
export const NAV = [
  {href: '/orchestrator', label: 'Desk', key: 'd'},
  {href: '/personal-trades', label: 'Trades', key: 't'},
  {href: '/market-insight', label: 'O/I Data', key: 'i'},
  {href: '/chart', label: 'Charts', key: 'c'},
  {href: '/news', label: 'News', key: 'n'},
  {href: '/portfolio', label: 'Portfolio'},
  {href: '/backtesting', label: 'Backtest'},
  {href: '/paper-ledger', label: 'Paper ledger'},
  {href: '/session', label: 'System Check'},
  {href: '/settings', label: 'Settings'},
  {href: '/system', label: 'System'},
  {href: '/batches', label: 'Batch jobs'},
  {href: '/development', label: 'Development board', localOnly: true},
  {href: '/ux-designs', label: 'UX designs', localOnly: true},
  // AIAD uses a separate local service port that is not exposed by the app's Tailscale Serve entry point.
  {href: AIAD_URL, label: 'AI & Data (AIAD) ↗', short: 'AIAD ↗', external: true, localOnly: true},
];

// Pages reached outside the bar (links, redirects). Names only, so the strip can name them; routes are untouched.
export const OTHER_PAGES = {
  '/': 'Dashboard', '/audit': 'Audit', '/ledger-maintenance': 'Ledger maintenance',
  '/chat': 'Chat', '/kite-callback': 'Kite login',
};

// Phone bottom bar (T-394.7): Desk (the Orchestrator page) · Trades · Insight · More (a sheet with every other page).
export const PHONE_BAR = [
  {href: '/orchestrator', label: 'Desk', title: 'Desk'},
  {href: '/personal-trades', label: 'Trades', title: 'Trades'},
  {href: '/market-insight', label: 'O/I Data', title: 'O/I Data'},
];

/** Hide this-PC-only items unless the page is open on this PC (`local` true; null = not known yet = hidden). */
export const visibleItems = (items, local) => items.filter((item) => !item.localOnly || local === true);

/** The bar's items for this viewer (this-PC-only items hidden off this PC). */
export const navItems = (local) => visibleItems(NAV, local);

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

// Keep document/browser titles descriptive even when the navigation uses compact labels.
const DOCUMENT_TITLES = {
  '/personal-trades': 'Personal trades', '/market-insight': 'Market insight', '/chart': 'Live chart',
  '/paper-ledger': 'Paper ledger',
  '/news': 'Market news', '/backtesting': 'Research lab', '/session': 'Session and checks',
  '/insight': 'Market insight',
};

export function documentTitleV2(pathname) {
  if (DOCUMENT_TITLES[pathname]) return DOCUMENT_TITLES[pathname];
  const prefix = Object.keys(DOCUMENT_TITLES).find((route) => pathname && pathname.startsWith(`${route}/`));
  return prefix ? DOCUMENT_TITLES[prefix] : pageNameV2(pathname);
}

/** True when a bar item names the page (highlighted), so the strip need not repeat the name on wide screens. */
export const namedInNav = (pathname, local = true) => navItems(local).some((item) => !item.external && isActive(pathname, item.href));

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
