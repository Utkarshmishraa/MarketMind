'use client';
// T-394 App shell v2 (behind ?shell=v2; docs/designs/T-394-app-shell.md, user-approved v1, with the trader/UX review's
// must-fixes). Phase 1: navigation by job (T-394.1), one status strip with one shared status hook (T-394.2), the page
// name rule inside v2 only, keyboard and targets (skip link, `g` shortcuts, ? help), and the phone bottom bar with a
// More sheet (T-394.7). The global critical banner + sound ownership (T-394.3) is passed in as `banner` by AppShell (it is
// mounted in shell v1 too). Not here yet: the palette (T-394.5), the LAN
// link rewrite (T-394.6) and the route clean-up (T-394.8).
import Link from 'next/link';
import {useRouter} from 'next/navigation';
import {createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState} from 'react';
import {requestRefresh, MIA_REFRESHED_EVENT} from '@/lib/mia-refresh';
import {MARKETMIND_VERSION} from '@/lib/version';
import {useShellStatus} from '@/lib/use-shell-status';
import CardGuide from '../CardGuide';
import styles from './ShellV2.module.css';
import Strip from './Strip';
import {tabTitle} from './model';
import {BRAND, HOME, PHONE_BAR, SHORTCUTS, isActive, isTypingTarget, navItems, namedInNav, pageNameV2} from './nav';
import {readLearn, writeLearn} from './teaching';

/** Pages inside the v2 shell can ask whether the strip already names them (the page name rule). */
export const ShellV2Context = createContext({on: false, pageName: ''});
export const useShellV2 = () => useContext(ShellV2Context);

// Pages whose own heading is the content (a stand-alone status page), so their h1 stays visible.
const KEEP_TITLE = new Set(['/kite-callback']);

// The visible tab text and accessible name use the same canonical page label; the measured overflow keeps the bar usable.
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

/**
 * T-607: how many bar items fit in `avail` px (pure, unit-tested). `widths` are the items' widths in order; when not all
 * fit, the overflow button (`moreWidth`) is reserved and the items after the last one that fits move into its list.
 */
export function fitCount(widths, avail, gap = 0, moreWidth = 0) {
  const total = widths.reduce((a, w) => a + w, 0) + gap * Math.max(0, widths.length - 1);
  if (!(avail > 0) || total <= avail) return widths.length;
  let used = moreWidth, n = 0;
  for (const w of widths) {
    if (used + (n ? gap : 0) + w > avail) break;
    used += (n ? gap : 0) + w; n += 1;
  }
  return n;
}

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

/**
 * The bar's fit: measures a hidden copy of every item (same classes, so short labels and density count) against the
 * nav's width, on every resize. Everything is on the bar when it fits; otherwise the last items go into the overflow list.
 */
function useBarFit(navRef, measureRef, count, pathname) {
  const [fit, setFit] = useState(count);
  useIsoLayoutEffect(() => {
    const nav = navRef.current, measure = measureRef.current;
    if (!nav || !measure || typeof ResizeObserver === 'undefined') return undefined;
    const run = () => {
      const kids = [...measure.children];
      const more = kids.pop();
      const gap = parseFloat(getComputedStyle(measure).columnGap) || 0;
      setFit(fitCount(kids.map((k) => k.getBoundingClientRect().width), nav.clientWidth - (parseFloat(getComputedStyle(nav).paddingLeft) || 0), gap, (more?.getBoundingClientRect().width || 0) + gap));
    };
    run();
    const ro = new ResizeObserver(run);
    ro.observe(nav); ro.observe(measure);
    return () => ro.disconnect();
  }, [navRef, measureRef, count, pathname]);
  return Math.min(fit, count);
}

const HELP = [['g d', 'Orchestrator (desk)'], ['g t', 'Personal trades'], ['g i', 'Market insight'], ['g h', 'Dashboard'],
  ['g c', 'Live chart'], ['g n', 'News'], ['?', 'this help'], ['Esc', 'close']];

export default function ShellV2({children, pathname, local = null, density = 'comfort', onDensity = () => {}, onLogout = () => {},
  statusFetchers = null, banner = null}) {
  const router = useRouter();
  const status = useShellStatus(statusFetchers);
  const [now, setNow] = useState(null);
  const [moreOpen, setMoreOpen] = useState(false);   // the overflow list (only when the bar is too narrow for every item)
  const [sheetOpen, setSheetOpen] = useState(false);
  const [help, setHelp] = useState(false);
  const [learn, setLearn] = useState(false);
  const [refreshedAt, setRefreshedAt] = useState(null);
  const moreRef = useRef(null);
  const navRef = useRef(null);
  const measureRef = useRef(null);
  const pageName = pageNameV2(pathname);
  const items = navItems(local);
  const fit = useBarFit(navRef, measureRef, items.length, pathname);
  const shown = items.slice(0, fit), hidden = items.slice(fit);
  const moreActive = hidden.some((i) => !i.external && isActive(pathname, i.href));
  const homeActive = isActive(pathname, HOME.href) || pathname === '/';
  // the phone sheet lists every page the bottom bar does not, the Dashboard first
  const sheetItems = [HOME, ...items.filter((i) => !PHONE_BAR.some((b) => b.href === i.href))];

  useEffect(() => {
    setNow(Date.now()); setRefreshedAt(Date.now()); setLearn(readLearn());
    const tick = setInterval(() => setNow(Date.now()), 1000);
    const onRefreshed = (event) => setRefreshedAt(Number(event?.detail?.at) || Date.now());
    window.addEventListener(MIA_REFRESHED_EVENT, onRefreshed);
    return () => { clearInterval(tick); window.removeEventListener(MIA_REFRESHED_EVENT, onRefreshed); };
  }, []);
  useEffect(() => { document.title = tabTitle(pageName); }, [pageName]);
  useEffect(() => { setMoreOpen(false); setSheetOpen(false); setHelp(false); }, [pathname]);

  // Esc closes the More disclosure / sheet / help (focus returns to the trigger); a click outside closes More.
  useEffect(() => {
    if (!moreOpen && !sheetOpen && !help) return undefined;
    const onKey = (event) => {
      if (event.key !== 'Escape') return;
      const trigger = document.querySelector(sheetOpen ? '[data-shell-sheet]' : '[data-shell-more]');
      setMoreOpen(false); setSheetOpen(false); setHelp(false);
      trigger?.focus?.();
    };
    const onPointer = (event) => { if (moreOpen && !moreRef.current?.contains(event.target)) setMoreOpen(false); };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointer);
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('pointerdown', onPointer); };
  }, [moreOpen, sheetOpen, help]);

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
  const close = () => { setMoreOpen(false); setSheetOpen(false); };
  const hideTitle = !KEEP_TITLE.has(pathname);

  return (
    <ShellV2Context.Provider value={{on: true, pageName}}>
      <div className={`app-shell viewport-layout shell-v2 ${styles.root}${pathname === '/orchestrator' ? ' orchestrator-layout' : ''}`} data-shell="v2">
        <a href="#shell-content" className={styles.skip}>Skip to content</a>
        <header className={styles.bar}>
          <div className={styles.row}>
            {/* T-607: the logo is the single link to the Dashboard; the version tag is a plain label */}
            <Link className={homeActive ? `${styles.brand} ${styles.brandActive}` : styles.brand} href={HOME.href} prefetch={true}
              aria-label={`${BRAND}: ${HOME.label}`} title={`${HOME.label} (${BRAND} home · version ${MARKETMIND_VERSION})`} aria-current={homeActive ? 'page' : undefined}>{BRAND}</Link>
            <span className={styles.version} aria-label={`Version ${MARKETMIND_VERSION}`} title={`Version ${MARKETMIND_VERSION}`} data-testid="marketmind-version">{MARKETMIND_VERSION}</span>
            <nav className={styles.nav} aria-label="Primary" ref={navRef}>
              <div className={styles.navList} data-shell-nav-list>
                {shown.map((item) => <NavItem key={item.href} item={item} pathname={pathname} className={styles.link} />)}
              </div>
              <div className={styles.navMeasure} ref={measureRef} aria-hidden="true">
                {items.map((item) => (
                  <span key={item.href}
                    className={isActive(pathname, item.href) ? `${styles.link} ${styles.active}` : styles.link}>
                    {navText(item)}
                  </span>
                ))}
                <span className={styles.link}>More (99) ▾</span>
              </div>
              {hidden.length ? (
                <div className={styles.more} ref={moreRef}>
                  <button type="button" className={`${styles.link}${moreActive ? ` ${styles.active}` : ''}`} data-shell-more
                    aria-expanded={moreOpen} aria-controls="shell-more" aria-label={`More pages (${hidden.length})`} onClick={() => setMoreOpen((x) => !x)}>
                    More ({hidden.length}) <span aria-hidden="true">▾</span></button>
                  {moreOpen ? (
                    <ul id="shell-more" className={styles.morePanel}>
                      {hidden.map((item) => <li key={item.href}><NavItem item={item} pathname={pathname} className={styles.moreLink} onNavigate={close} short={false} /></li>)}
                    </ul>
                  ) : null}
                </div>
              ) : null}
            </nav>
            {local === false ? <button type="button" className={styles.btn} onClick={onLogout}>Log out</button> : null}
          </div>
          <Strip pageName={pageName} pageInNav={namedInNav(pathname, local === true) && !moreActive} status={status} now={now} learn={learn} onLearn={toggleLearn} density={density}
            onDensity={onDensity} onRefresh={() => requestRefresh('shell')} refreshedAt={refreshedAt} />
        </header>

        <div className="app-content">
          {banner}
          <div id="shell-content" tabIndex={-1} data-page-title={hideTitle ? 'strip' : 'page'} className={`content-wrap ${styles.content}${hideTitle ? ` ${styles.hideTitle}` : ''}`}>
            {children}
          </div>
          <CardGuide pathname={pathname} />
        </div>

        <nav className={styles.phoneBar} aria-label="Phone navigation">
          {PHONE_BAR.map((item) => (
            <Link key={item.href} href={item.href} title={item.title} aria-current={isActive(pathname, item.href) ? 'page' : undefined}
              className={isActive(pathname, item.href) ? `${styles.phoneLink} ${styles.active}` : styles.phoneLink}>{item.label}</Link>
          ))}
          <button type="button" className={`${styles.phoneLink}${moreActive ? ` ${styles.active}` : ''}`} data-shell-sheet
            aria-expanded={sheetOpen} aria-controls="shell-sheet" onClick={() => setSheetOpen((x) => !x)}>More</button>
        </nav>
        {sheetOpen ? (
          <div id="shell-sheet" className={styles.sheet} role="dialog" aria-modal="true" aria-label="More pages">
            <div className={styles.sheetHead}>
              <strong>More</strong>
              <button type="button" className={styles.sheetClose} onClick={() => setSheetOpen(false)}>Close</button>
            </div>
            <ul className={styles.moreItems}>
              {sheetItems.map((item) => <li key={item.href}><NavItem item={item} pathname={pathname} className={styles.sheetLink} onNavigate={close} short={false} /></li>)}
            </ul>
            <div className={styles.sheetControls} role="group" aria-label="Display and learning">
              <button type="button" className={styles.btn} aria-pressed={learn} onClick={toggleLearn}>Learn {learn ? 'ON' : 'OFF'}</button>
              <button type="button" className={styles.btn} onClick={() => requestRefresh('shell')}>Refresh (read-only)</button>
              <div className={styles.seg} role="group" aria-label="Display density">
                <button type="button" aria-pressed={density === 'comfort'} onClick={() => onDensity('comfort')}>Comfort</button>
                <button type="button" aria-pressed={density === 'compact'} onClick={() => onDensity('compact')}>Compact</button>
              </div>
            </div>
            {local === false ? <button type="button" className={styles.sheetLink} onClick={onLogout}>Log out</button> : null}
            <p className={styles.dim}>Read-only · No live orders</p>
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
