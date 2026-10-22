'use client';
// The one app shell (T-394, T-1198; owner 21 Oct "one purpose one component"), rendered by app/layout.jsx on every page:
// navigation by job (page tabs, footer links, the phone page menu), one status strip with one shared status hook
// (T-394.2), the page name rule, keyboard and targets (skip link, `g` shortcuts, ? help), the UI preferences (density,
// trusted location) and the CRITICAL banner (T-394.3), mounted once here for every page.
import Link from 'next/link';
import {usePathname, useRouter} from 'next/navigation';
import {useCallback, useEffect, useState} from 'react';
import {isTrustedAppLocation} from '@/lib/app-access';
import {requestRefresh, MIA_REFRESHED_EVENT} from '@/lib/mia-refresh';
import {MARKETMIND_VERSION} from '@/lib/version';
import {useShellStatus} from '@/lib/use-shell-status';
import GlobalAlerts from '../alerts-global/GlobalAlerts';
import CardGuide from '../CardGuide';
import styles from './Shell.module.css';
import Strip, {HeaderStatus} from './Strip';
import {tabTitle} from './model';
import {SHORTCUTS, documentTitleFor, isActive, isTypingTarget, footerItems, namedInNav, pageMenuItems, pageNameFor, pageTabItems} from './nav';
import {readLearn, writeLearn} from './teaching';

const DENSITY_KEY = 'mia.density';   // UI preference only (comfort | compact); nothing sensitive. The Desk reads the same key.

// Pages whose own heading is the content (a stand-alone status page), so their h1 stays visible.
const KEEP_TITLE = new Set(['/kite-callback']);

// Desktop tabs use the compact visible label and retain the full page name for assistive technology.
const navText = (item) => item.short || item.label;

function NavItem({item, pathname, className, onNavigate, short = true}) {
  const named = short && item.short ? {'aria-label': item.label, title: item.label} : {};
  const text = short ? navText(item) : item.label;
  if (item.external) {
    return <a href={item.href} className={className} target="_blank" rel="noopener noreferrer" onClick={onNavigate} {...named}>{text}</a>;
  }
  const active = isActive(pathname, item.href);
  return (
    <Link href={item.href} prefetch={false} aria-current={active ? 'page' : undefined} onClick={onNavigate} {...named}
      className={active ? `${className} ${styles.active}` : className}>{text}</Link>
  );
}

const HELP = [['g d', 'Desk'], ['g t', 'Trades'], ['g i', 'Insight'], ['g h', 'Dashboard'],
  ['g c', 'Charts'], ['g a', 'AI'], ['g n', 'News'], ['?', 'this help'], ['Esc', 'close']];

/**
 * `pathname` and `local` default to the current route and to this browser's location (known after mount); tests pass
 * them to render one route or one machine without a router.
 */
export default function Shell({children, pathname: pathnameProp, local: localProp, statusFetchers = null}) {
  const router = useRouter();
  const routePath = usePathname();
  const pathname = pathnameProp ?? routePath;
  const [trusted, setTrusted] = useState(null);   // null until known: no Log out flash on this PC
  const local = localProp ?? trusted;
  const [density, setDensity] = useState('comfort');
  const status = useShellStatus(statusFetchers, pathname);
  const [now, setNow] = useState(null);
  const [pageMenuOpen, setPageMenuOpen] = useState(false);
  const [help, setHelp] = useState(false);
  const [learn, setLearn] = useState(false);
  const [refreshedAt, setRefreshedAt] = useState(null);
  const pageName = pageNameFor(pathname);
  const documentName = documentTitleFor(pathname);
  const tabs = pageTabItems(local === true);
  const links = footerItems(local === true);
  const menuItems = pageMenuItems(local === true);

  useEffect(() => setTrusted(isTrustedAppLocation(window.location)), []);
  useEffect(() => {
    let stored = null;
    try { stored = window.localStorage.getItem(DENSITY_KEY); } catch { /* storage blocked: keep the default */ }
    if (stored === 'compact' || stored === 'comfort') setDensity(stored);
  }, []);
  useEffect(() => { document.documentElement.dataset.density = density; }, [density]);
  const chooseDensity = useCallback((next) => {
    setDensity(next);
    try { window.localStorage.setItem(DENSITY_KEY, next); } catch { /* preference not remembered */ }
  }, []);

  useEffect(() => {
    setNow(Date.now()); setRefreshedAt(Date.now()); setLearn(readLearn());
    const tick = setInterval(() => setNow(Date.now()), 1000);
    const onRefreshed = (event) => setRefreshedAt(Number(event?.detail?.at) || Date.now());
    window.addEventListener(MIA_REFRESHED_EVENT, onRefreshed);
    return () => { clearInterval(tick); window.removeEventListener(MIA_REFRESHED_EVENT, onRefreshed); };
  }, []);
  useEffect(() => { document.title = tabTitle(documentName); }, [documentName]);
  useEffect(() => { setPageMenuOpen(false); setHelp(false); }, [pathname]);

  // Esc closes the phone page menu / help (focus returns to the trigger).
  useEffect(() => {
    if (!pageMenuOpen && !help) return undefined;
    const onKey = (event) => {
      if (event.key !== 'Escape') return;
      const trigger = document.querySelector('[data-page-menu]');
      setPageMenuOpen(false); setHelp(false);
      trigger?.focus?.();
    };
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); };
  }, [pageMenuOpen, help]);

  // `g` + key go-to shortcuts and `?` help; ignored while typing or with a modifier key (review must-fix 7).
  useEffect(() => {
    let armed = 0;
    const onKey = (event) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || isTypingTarget(event.target)) return;
      if (event.key === '?') { setHelp((x) => !x); return; }
      if (event.key === 'g') { armed = Date.now(); return; }
      if (armed && Date.now() - armed < 1500 && SHORTCUTS[event.key]) {
        armed = 0;
        event.preventDefault();
        router.push(SHORTCUTS[event.key]);
        return;
      }
      armed = 0;
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [router]);

  const toggleLearn = useCallback(() => setLearn((on) => { writeLearn(!on); return !on; }), []);
  const close = () => setPageMenuOpen(false);
  const hideTitle = !KEEP_TITLE.has(pathname);

  return (
    <div className={`app-shell viewport-layout ${styles.root}${pathname === '/orchestrator' ? ' orchestrator-layout' : ''}`} data-shell="app"
      data-local={local === null ? 'unknown' : String(local === true)}>   {/* T-1051 gate 18 Oct: the nav settles once this is known */}
      <a href="#shell-content" className={styles.skip}>Skip to content</a>
      <header className={styles.bar}>
        <div className={styles.row}>
          {/* T-1141 (owner 20 Oct): product name and the page tabs on the left; status on the right (HeaderStatus) */}
          <b className={styles.brand} data-testid="shell-brand">MarketMind</b>
          <nav className={styles.nav} aria-label="Page tabs">
            {tabs.map((item) => <NavItem key={item.href} item={item} pathname={pathname} className={styles.link} />)}
          </nav>
          <HeaderStatus status={status} now={now} />
          <button type="button" className={styles.pageMenuButton} data-page-menu aria-expanded={pageMenuOpen}
            aria-controls="shell-pages" aria-label="Open page menu" onClick={() => setPageMenuOpen((open) => !open)}>Pages</button>
        </div>
      </header>

      <div className="app-content">
        <GlobalAlerts pathname={pathname} readOnly={status.context?.readOnly} />
        <div id="shell-content" tabIndex={-1} data-page-title={hideTitle ? 'strip' : 'page'} className={`content-wrap ${styles.content}${hideTitle ? ` ${styles.hideTitle}` : ''}`}>
          {children}
        </div>
        <CardGuide pathname={pathname} />
      </div>

      <footer className={styles.footer}>
        <Strip pageName={pageName} pageInNav={namedInNav(pathname, local === true)} status={status} now={now} learn={learn} onLearn={toggleLearn} density={density}
          onDensity={chooseDensity} onRefresh={() => requestRefresh('shell')} refreshedAt={refreshedAt} onHelp={() => setHelp((open) => !open)} />
        <div className={styles.footerMeta}>
          <span className={styles.version} aria-label={`Version ${MARKETMIND_VERSION}`} title={`Version ${MARKETMIND_VERSION}`} data-testid="marketmind-version">{MARKETMIND_VERSION}</span>
          <nav className={styles.footerLinks} aria-label="Other pages">
            {links.map((item) => <NavItem key={item.href} item={item} pathname={pathname} className={styles.footerLink} short={false} />)}
          </nav>
        </div>
      </footer>
      {pageMenuOpen ? (
        <div id="shell-pages" className={styles.pageMenu} role="dialog" aria-modal="true" aria-label="Pages">
          <div className={styles.sheetHead}>
            <strong>Pages</strong>
            <button type="button" className={styles.sheetClose} onClick={close}>Close</button>
          </div>
          <ul className={styles.moreItems}>
            {menuItems.map((item) => <li key={item.href}><NavItem item={item} pathname={pathname} className={styles.sheetLink} onNavigate={close} short={false} /></li>)}
          </ul>
        </div>
      ) : null}
      {help ? (
        <div className={styles.help} role="dialog" aria-label="Keyboard shortcuts">
          <strong>Keyboard</strong>
          <dl>{HELP.map(([k, d]) => <div key={k}><dt><kbd>{k}</kbd></dt><dd>{d}</dd></div>)}</dl>
          <p className={styles.dim}>Shortcuts are ignored while you type in a field. They do not reach inside the Orchestrator frame.</p>
          <button type="button" className={styles.btn} onClick={() => setHelp(false)}>Close</button>
        </div>
      ) : null}
    </div>
  );
}
