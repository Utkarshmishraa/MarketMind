'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {useCallback, useEffect, useRef, useState} from 'react';
import CardGuide from './CardGuide';
import GlobalAlerts from './alerts-global/GlobalAlerts';
import HeaderStatus from './HeaderStatus';
import ShellV2 from './shell-v2/ShellV2';
import {useShellMode} from './shell-v2/switch';

import { AIAD_URL } from '@/lib/aiad';

// Layered header (user 6 Oct, UI review): layer 1 = brand, navigation, More, density, Log out; layer 2 = HeaderStatus
// (status strip); layer 3 = page tabs, only on pages that have them (SectionDeck). Each layer is one slim line.
// Top header navigation (user 6 Oct, after the first live session): the left rail is gone so pages use the full width.
// Primary links sit in the bar; rarely used ones live under "More". Everything collapses into a menu on narrow screens.
const PRIMARY_GROUPS = [
  [
    { href: '/session', label: 'Session and checks' },
    { href: '/personal-trades', label: 'Personal trades' },
    { href: '/dashboard', label: 'Dashboard' },
    { href: '/market-insight', label: 'Market insight' },
    { href: '/orchestrator', label: 'Desk' },   // renamed from Orchestrator (user, 8 Oct)
    { href: '/news', label: 'Market news' },
    { href: '/portfolio', label: 'Portfolio' },
  ],
  [
    { href: '/backtesting', label: 'Research lab' },
    { href: '/chart', label: 'Live chart' },
  ],
  [
    { href: '/settings', label: 'Settings' },
  ],
];

const MORE_ITEMS = [
  { href: '/system', label: 'System' },
  { href: '/batches', label: 'Batch jobs' },
  { href: '/development', label: 'Development board', localOnly: true },
  { href: '/ux-designs', label: 'UX designs', localOnly: true },   // T-390: design approval (reviews saved on this PC only)
  // AI models, local AI runtime and research data are AIAD's responsibility (separate app, :3100).
  // localOnly: AIAD is not offered over home Wi-Fi (T-231), only on this PC.
  { href: AIAD_URL, label: 'AI & Data (AIAD) ↗', external: true, localOnly: true },
];

// Pages reached outside the bar (links, redirects); the status strip names the page once, so pages carry no visible title.
const OTHER_PAGES = {
  '/': 'Dashboard', '/audit': 'Audit', '/ledger-maintenance': 'Ledger maintenance',
  '/chat': 'Chat',
};

/** The one page name shown in the header (layer 2). */
export function pageNameFor(pathname) {
  const all = [...PRIMARY_GROUPS.flat(), ...MORE_ITEMS].filter((item) => !item.external);
  const exact = all.find((item) => item.href === pathname);
  if (exact) return exact.label;
  const prefix = all.find((item) => pathname && pathname.startsWith(`${item.href}/`));
  return prefix ? prefix.label : OTHER_PAGES[pathname] || '';
}

/**
 * T-385 (user 7 Oct, "one page name only"): true when the page is a link in the top bar. On a screen wide enough to
 * show the bar (>= 1340 px, globals.css) the highlighted link already names the page, so the status strip hides its
 * copy of the name there; narrower screens (menu collapsed) and pages outside the bar keep the strip's name.
 */
export function pageInPrimaryNav(pathname) {
  return PRIMARY_GROUPS.flat().some((item) => item.href === pathname);
}

const DENSITY_KEY = 'athena.density';   // UI preference only (comfort | compact); nothing sensitive
const visible = (items, local) => items.filter((item) => !item.localOnly || local);

function NavLink({item, active, className, onNavigate}) {
  if (item.external) {
    return <a href={item.href} className={className} target="_blank" rel="noopener noreferrer" onClick={onNavigate}>{item.label}</a>;
  }
  return (
    <Link href={item.href} prefetch={true} aria-current={active ? 'page' : undefined} onClick={onNavigate}
      className={active ? `${className} active` : className}>{item.label}</Link>
  );
}

export default function AppShell({ children, initialShell = null }) {
  const pathname = usePathname();
  const shellMode = useShellMode(initialShell);   // T-394 / D-30: v2 by default; ?shell=v1 (remembered as mia.shell) keeps the old shell
  const [local,setLocal]=useState(null);   // null until known: no Log out flash on this PC
  const [menuOpen, setMenuOpen] = useState(false);   // phone / narrow hamburger
  const [moreOpen, setMoreOpen] = useState(false);   // "More" dropdown on wide screens
  const [density, setDensity] = useState('comfort');
  const moreRef = useRef(null);
  const headerRef = useRef(null);

  useEffect(()=>setLocal(['localhost','127.0.0.1','[::1]'].includes(window.location.hostname)),[]);
  useEffect(() => {
    let stored = null;
    try { stored = window.localStorage.getItem(DENSITY_KEY); } catch { /* storage blocked: keep the default */ }
    if (stored === 'compact' || stored === 'comfort') setDensity(stored);
  }, []);
  useEffect(() => { document.documentElement.dataset.density = density; }, [density]);
  // A page change closes any open menu.
  useEffect(() => { setMenuOpen(false); setMoreOpen(false); }, [pathname]);
  // Esc closes menus (focus returns to the trigger); a click outside the header closes the "More" dropdown.
  useEffect(() => {
    if (!menuOpen && !moreOpen) return undefined;
    const onKey = (event) => {
      if (event.key !== 'Escape') return;
      const trigger = headerRef.current?.querySelector(menuOpen ? '[data-nav-toggle]' : '[data-nav-more]');
      setMenuOpen(false); setMoreOpen(false);
      trigger?.focus();
    };
    const onPointer = (event) => { if (moreOpen && !moreRef.current?.contains(event.target)) setMoreOpen(false); };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointer);
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('pointerdown', onPointer); };
  }, [menuOpen, moreOpen]);
  const chooseDensity = useCallback((next) => {
    setDensity(next);
    try { window.localStorage.setItem(DENSITY_KEY, next); } catch { /* preference not remembered */ }
  }, []);

  // T-231: the login screen stands alone; a phone on the home Wi-Fi gets a Log out control.
  if (pathname === '/login') return <>{children}</>;
  const logout = async () => {
    await fetch('/api/web-access/logout', { method: 'POST', cache: 'no-store' }).catch(() => null);
    // With the Docker + Tailscale path, Tailscale itself is the access control and the app passcode gate may be off.
    // Returning to a protected page lets an enabled gateway send the browser to /login, while an ungated deployment
    // stays usable instead of stranding the user on a passcode form that cannot accept a login.
    window.location.replace('/dashboard');
  };
  if (shellMode === 'v2') {
    return <ShellV2 pathname={pathname} local={local} density={density} onDensity={chooseDensity} onLogout={logout}
      banner={<GlobalAlerts pathname={pathname} />}>{children}</ShellV2>;
  }
  const more = visible(MORE_ITEMS, local);
  const moreActive = more.some((item) => !item.external && pathname === item.href);
  const closeMenus = () => { setMenuOpen(false); setMoreOpen(false); };

  return (
    <div className={`app-shell viewport-layout ${pathname === '/orchestrator' ? 'orchestrator-layout' : ''}`}>
      <header className="topbar" ref={headerRef}>
        <div className="topbar-row">
          <Link className="topbar-brand" href="/dashboard" aria-label="Athena Market Intelligence: dashboard">
            <span className="topbar-brand-name">Athena</span>
          </Link>

          <nav className="topbar-nav" aria-label="Primary">
            {PRIMARY_GROUPS.map((items, index) => (
              <div key={index} className="topbar-group">
                {items.map((item) => (
                  <NavLink key={item.href} item={item} className="topbar-link" active={pathname === item.href || false} />
                ))}
              </div>
            ))}
            {more.length > 0 ? (
              <div className="topbar-group topbar-more" ref={moreRef}>
                <button type="button" className={`topbar-link topbar-more-button${moreActive ? ' active' : ''}`} data-nav-more
                  aria-haspopup="true" aria-expanded={moreOpen} aria-controls="topbar-more-menu"
                  onClick={() => setMoreOpen((open) => !open)}>More <span aria-hidden="true">▾</span></button>
                {moreOpen ? (
                  <div className="topbar-menu" id="topbar-more-menu">
                    {more.map((item) => (
                      <NavLink key={item.href} item={item} className="topbar-link" onNavigate={closeMenus} active={pathname === item.href || false} />
                    ))}
                    <div className="topbar-menu-note">Read-only · No live orders</div>
                  </div>
                ) : null}
              </div>
            ) : null}
          </nav>

          <div className="topbar-side">
            <div className="density-toggle" role="group" aria-label="Display density">
              <button type="button" aria-pressed={density === 'comfort'} onClick={() => chooseDensity('comfort')} title="Larger text and spacing (default)">Comfort</button>
              <button type="button" aria-pressed={density === 'compact'} onClick={() => chooseDensity('compact')} title="Smaller text, more on screen">Compact</button>
            </div>
            {local === false ? <button type="button" className="topbar-link logout-link topbar-logout" onClick={logout}>Log out</button> : null}
            <button type="button" className="topbar-toggle" data-nav-toggle aria-expanded={menuOpen} aria-controls="topbar-mobile-menu"
              aria-label={menuOpen ? 'Close menu' : 'Open menu'} onClick={() => setMenuOpen((open) => !open)}>
              <span aria-hidden="true">{menuOpen ? '✕' : '☰'}</span> Menu
            </button>
          </div>
        </div>

        {menuOpen ? (
          <nav className="mobile-nav" id="topbar-mobile-menu" aria-label="Primary mobile navigation">
            {[...PRIMARY_GROUPS.flat(), ...more].map((item) => (
              <NavLink key={`m-${item.href}`} item={item} className="mobile-link" onNavigate={closeMenus}
                active={pathname === item.href || false} />
            ))}
            {local === false ? <button type="button" className="mobile-link logout-link" onClick={logout}>Log out</button> : null}
            <div className="topbar-menu-note">Read-only · No live orders</div>
          </nav>
        ) : null}
        {/* Layer 2: status strip (page name, session, Kite, data source, the one clock, the one refresh control). */}
        <HeaderStatus pageName={pageNameFor(pathname)} inNav={pageInPrimaryNav(pathname)} />
      </header>

      <div className="app-content">
        {/* T-394.3: the CRITICAL banner on every page (a safety feature: in v1 too; the header is unchanged). */}
        <GlobalAlerts pathname={pathname} />
        <div className="content-wrap">{children}</div>
        <CardGuide pathname={pathname} />
      </div>
    </div>
  );
}
