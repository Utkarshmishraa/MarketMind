'use client';
// T-394 App shell v2 (behind ?shell=v2; docs/designs/T-394-app-shell.md, user-approved v1, with the trader/UX review's
// must-fixes). Phase 1: navigation by job (T-394.1), one status strip with one shared status hook (T-394.2), the page
// name rule inside v2 only, keyboard and targets (skip link, `g` shortcuts, ? help), and the phone page menu. The global
// critical banner + sound ownership (T-394.3) is passed in as `banner` by AppShell (it is
// mounted in shell v1 too). Not here yet: the palette (T-394.5), the LAN
// link rewrite (T-394.6) and the route clean-up (T-394.8).
import Link from 'next/link';
import {useRouter} from 'next/navigation';
import {createContext, useCallback, useContext, useEffect, useState} from 'react';
import {requestRefresh, MIA_REFRESHED_EVENT} from '@/lib/mia-refresh';
import {MARKETMIND_VERSION} from '@/lib/version';
import {useShellStatus} from '@/lib/use-shell-status';
import CardGuide from '../CardGuide';
import styles from './ShellV2.module.css';
import Strip, {istStripClock} from './Strip';
import {tabTitle} from './model';
import {SHORTCUTS, documentTitleV2, isActive, isTypingTarget, footerItems, namedInNav, pageMenuItems, pageNameV2, pageTabItems} from './nav';
import {readLearn, writeLearn} from './teaching';

/** Pages inside the v2 shell can ask whether the strip already names them (the page name rule). */
export const ShellV2Context = createContext({on: false, pageName: ''});
export const useShellV2 = () => useContext(ShellV2Context);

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
    <Link href={item.href} prefetch={true} aria-current={active ? 'page' : undefined} onClick={onNavigate} {...named}
      className={active ? `${className} ${styles.active}` : className}>{text}</Link>
  );
}

const HELP = [['g d', 'Desk'], ['g t', 'Trades'], ['g i', 'Insight'], ['g h', 'Dashboard'],
  ['g c', 'Charts'], ['g n', 'News'], ['?', 'this help'], ['Esc', 'close']];

export default function ShellV2({children, pathname, local = null, density = 'comfort', onDensity = () => {}, onLogout = () => {},
  statusFetchers = null, banner = null}) {
  const router = useRouter();
  const status = useShellStatus(statusFetchers);
  const [now, setNow] = useState(null);
  const [pageMenuOpen, setPageMenuOpen] = useState(false);
  const [help, setHelp] = useState(false);
  const [learn, setLearn] = useState(false);
  const [refreshedAt, setRefreshedAt] = useState(null);
  const pageName = pageNameV2(pathname);
  const documentName = documentTitleV2(pathname);
  const clock = istStripClock(now);
  const tabs = pageTabItems(local === true);
  const links = footerItems(local === true);
  const menuItems = pageMenuItems(local === true);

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
    <ShellV2Context.Provider value={{on: true, pageName}}>
      <div className={`app-shell viewport-layout shell-v2 ${styles.root}${pathname === '/orchestrator' ? ' orchestrator-layout' : ''}`} data-shell="v2"
        data-local={local === null ? 'unknown' : String(local === true)}>   {/* T-1051 gate 18 Oct: the nav settles once this is known */}
        <a href="#shell-content" className={styles.skip}>Skip to content</a>
        <header className={styles.bar}>
          <div className={styles.row}>
            <nav className={styles.nav} aria-label="Page tabs">
              {tabs.map((item) => <NavItem key={item.href} item={item} pathname={pathname} className={styles.link} />)}
            </nav>
            <time className={styles.headerClock} data-chip="clock" dateTime={Number.isFinite(now) ? new Date(now).toISOString() : undefined}
              title={clock.time ? `${clock.time} IST · ${clock.day}` : undefined}>
              {clock.time}{clock.time ? <span className={styles.dim}> IST<span className={styles.clockDay}> · {clock.day}</span></span> : null}
            </time>
            <button type="button" className={styles.pageMenuButton} data-page-menu aria-expanded={pageMenuOpen}
              aria-controls="shell-pages" aria-label="Open page menu" onClick={() => setPageMenuOpen((open) => !open)}>Pages</button>
          </div>
        </header>

        <div className="app-content">
          {banner}
          <div id="shell-content" tabIndex={-1} data-page-title={hideTitle ? 'strip' : 'page'} className={`content-wrap ${styles.content}${hideTitle ? ` ${styles.hideTitle}` : ''}`}>
            {children}
          </div>
          <CardGuide pathname={pathname} />
        </div>

        <footer className={styles.footer}>
          <Strip pageName={pageName} pageInNav={namedInNav(pathname, local === true)} status={status} now={now} learn={learn} onLearn={toggleLearn} density={density}
            onDensity={onDensity} onRefresh={() => requestRefresh('shell')} refreshedAt={refreshedAt} onHelp={() => setHelp((open) => !open)} />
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
    </ShellV2Context.Provider>
  );
}
