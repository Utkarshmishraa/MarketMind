'use client';
// The one app shell (T-394, T-1198; T-1399 = T-1394 section 2, owner froze it 22 Oct ~20:50), rendered by app/layout.jsx
// on every page. One layout: a top-h header over the page content (content width only), and a full-height right rail
// with the Market & status panel on top (session, SHADOW, Kite, data age, open risk, the index prices: always visible)
// and the one Alert box under it (its foot: "Checked HH:MM" and the page's "About this page"). No footer: every footer item has a home (owner 22 Oct 19:05): the status pills are in
// the Market panel; the clock, Refresh + refreshed time, Help, Tour, Learn, Density and version are at the header's right
// end and in its ? menu; the Other pages links are page tabs (Trades > Holdings, Backtest > Paper, System > AI / Dev
// board). Also here: the page name rule, keyboard (skip link, `g` shortcuts, ? help), the UI preferences (density,
// trusted location). The phone (< 780 px) shows the index ticker under the header and the Alert box as a bottom bar.
import Link from 'next/link';
import {usePathname, useRouter, useSearchParams} from 'next/navigation';
import {Suspense, useCallback, useEffect, useRef, useState} from 'react';
import {LAYOUT} from '@/lib/ui-layout';
import {isTrustedAppLocation} from '@/lib/app-access';
import {requestRefresh, MIA_REFRESHED_EVENT} from '@/lib/mia-refresh';
import {useShellStatus} from '@/lib/use-shell-status';
import {useDataset} from '@/hooks/query-core';
import GlobalAlerts from '../alerts-global/GlobalAlerts';
import CardGuide, {PageHelp} from '../CardGuide';
import styles from './Shell.module.css';
import Strip from './Strip';
import MarketPanel from './MarketPanel';
import {CLOSED_PHASES, openRiskView, sessionView} from './market-panel';
import {quoteStaleLimit} from '@/lib/ui-core/age.js';
import {ContractQuickViewDrawer, ContractQuickViewProvider} from '../chart/quick-view-context';
import {DrawerProvider} from '../ui/Drawer';
import {useDismiss} from '../ui/Popover';
import {tabTitle} from './model';
import {setBaseTitle} from '@/components/alerts-global/tab-title';
import {SHORTCUTS, TESTER_AI, documentTitleFor, isTypingTarget, pageFor, pageMenuItems, pageTabs, pagesFor, testerPageAllowed} from './nav';
import {TOUR, readLearn, writeLearn} from './teaching';

const DENSITY_KEY = 'mia.density';   // UI preference only (comfort | compact); nothing sensitive. The Desk reads the same key.

// Pages whose own heading is the content (a stand-alone status page), so their h1 stays visible.
const KEEP_TITLE = new Set(['/kite-callback']);

const HELP = [['g h', 'Dashboard'], ['g d', 'Desk'], ['g t', 'Trades'], ['g i', 'Options'], ['g c', 'Charts'], ['g n', 'News'],
  ['g b', 'Backtest'], ['g s', 'System'], ['g a', 'System › AI'], ['?', 'this help'], ['Esc', 'close']];

/** The query string after mount (the tabs mark the active view); a Suspense boundary keeps static pages static. */
function SearchReader({onSearch}) {
  const params = useSearchParams();
  const search = params ? params.toString() : '';
  useEffect(() => { onSearch(search); }, [search, onSearch]);
  return null;
}

/**
 * `pathname` and `local` default to the current route and to this browser's location (known after mount); tests pass
 * them to render one route or one machine without a router.
 */
export function pageViewportBounds(rect, viewport) {
  const top = Math.min(viewport.height, Math.max(0, rect.top));
  const bottom = Math.max(top, Math.min(viewport.height, rect.bottom));
  const left = Math.min(viewport.width, Math.max(0, rect.left));
  const right = Math.max(left, Math.min(viewport.width, rect.right));
  return {top, right: viewport.width - right, bottom: viewport.height - bottom, width: right - left};
}

/** Fixed drawers use the visible page width, preserving the generated layout proportions. */
export function pageDrawerWidths(pageWidth, viewportWidth) {
  const phone = viewportWidth <= LAYOUT.bp.phone.maxWidth;
  return {drawerWidth: pageWidth * (phone ? 1 : LAYOUT.drawerPct / 100),
    drawerWideWidth: pageWidth * (phone ? 1 : LAYOUT.drawerWidePct / 100)};
}

export default function Shell({children, pathname: pathnameProp, local: localProp}) {
  const router = useRouter();
  const routePath = usePathname();
  const pathname = pathnameProp ?? routePath;
  const frame = useRef(null), content = useRef(null);
  useEffect(() => {
    const host = frame.current, surface = content.current;
    if (!host || !surface) return undefined;
    // T-2086: a scrolling page can be taller than the viewport. Every drawer still
    // occupies the measured visible page area, leaving the header and rail usable.
    const measure = () => {
      const box = pageViewportBounds(surface.getBoundingClientRect(), {width: window.innerWidth, height: window.innerHeight});
      for (const [key, value] of Object.entries({...box, ...pageDrawerWidths(box.width, window.innerWidth)})) host.style.setProperty(`--shell-content-${key.replace(/[A-Z]/g, letter => `-${letter.toLowerCase()}`)}`, `${value}px`);
    };
    const observer = new ResizeObserver(measure);
    observer.observe(surface);
    window.addEventListener('resize', measure);
    measure();
    return () => { observer.disconnect(); window.removeEventListener('resize', measure); };
  }, []);
  const [search, setSearch] = useState('');
  const [trusted, setTrusted] = useState(null);   // null until known: no Log out flash on this PC
  const local = localProp ?? trusted;
  const [density, setDensity] = useState('comfort');
  const status = useShellStatus();
  // open risk for the Market panel: the risk-day dataset (one key and one read for the browser, shared with Trades)
  const riskQuery = useDataset('riskDay');
  const risk = {data: riskQuery.data ?? null, loading: riskQuery.isPending, error: riskQuery.error ? riskQuery.error.message : ''};
  const [now, setNow] = useState(null);
  const [pageMenuOpen, setPageMenuOpen] = useState(false);
  const [help, setHelp] = useState(false);
  const [tour, setTour] = useState(false);
  const [learn, setLearn] = useState(false);
  const [refreshedAt, setRefreshedAt] = useState(null);
  const page = pageFor(pathname);
  const documentName = documentTitleFor(pathname, search);
  // T-1917: a tester (the server's answer from the request headers, /api/shell/machine access) sees only seven pages.
  // T-1953: until that answer arrives no owner-only link is shown. gate 26 Oct: nor does the header move when it arrives: the
  // owner's list is drawn with its owner-only pages and tabs held (their space kept, invisible, not links), so the owner
  // sees them appear in place and nothing shifts; a tester's answer drops them (routes stay guarded by middleware).
  const access = status?.machine?.access;
  const roleKnown = access != null;
  const tester = access === 'tester';
  const hold = (items) => (roleKnown ? items : items.map((x) => (testerPageAllowed(x.href) ? x : {...x, held: true})));
  const pages = (tester ? pagesFor('tester') : hold(pagesFor('owner'))).map((p) => ({href: p.href, label: p.label, held: p.held,
    active: page?.id === p.id || (p.id === TESTER_AI.id && page?.id === 'system')}));
  // the this-PC-only tabs are drawn until the location says otherwise, so the header never grows after load on this PC
  const allTabs = pageTabs(pathname, search, local !== false && !tester);
  const tabs = tester ? allTabs.filter((t) => testerPageAllowed(t.href)) : hold(allTabs);
  const owner = roleKnown && !tester;
  const menuItems = pageMenuItems(local === true && owner).filter((item) => owner || testerPageAllowed(item.href));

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
  useEffect(() => { setBaseTitle(tabTitle(documentName)); }, [documentName]);   // T-1607: the one title writer (alerts-global/tab-title.js)
  useEffect(() => { setPageMenuOpen(false); setHelp(false); setTour(false); }, [pathname]);
  // T-1661 dev perf capture: the page-timing beacon, loaded after the first paint (its own small chunk) only while the
  // switch is on (deploy/ops.conf PERF_CAPTURE_ENABLED -> /api/shell/machine perfCapture; retire: docs/SYSTEM_STATUS.md
  // "Retire the dev perf capture")
  const perfCapture = status?.machine?.perfCapture === true;
  useEffect(() => {
    if (!perfCapture) return undefined;
    let live = true;
    const frame = requestAnimationFrame(() => setTimeout(() => {
      import('@/lib/page-timing').then(m => { if (live) m.pageView(pathname); }).catch(() => {});
    }, 0));
    return () => { live = false; cancelAnimationFrame(frame); };
  }, [pathname, perfCapture]);

  // Esc or a click outside closes the phone page menu / help / tour (T-1942: the shared useDismiss; Esc puts focus back
  // on the trigger). The trigger of each counts as inside, so its own click toggles.
  const pagesBox = useRef(null), helpBox = useRef(null), tourBox = useRef(null);
  useDismiss(pageMenuOpen, () => setPageMenuOpen(false), [pagesBox, '[data-page-menu]'], '[data-page-menu]');
  useDismiss(help, () => setHelp(false), [helpBox], '[data-control="menu"]');
  useDismiss(tour, () => setTour(false), [tourBox], '[data-control="menu"]');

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
  // T-1475: the one Contract quick view of the app (opened from any page, the Alert box and the framed Desk)
  const quoteClosed = CLOSED_PHASES.has(sessionView(status, now).id);

  return (
    <ContractQuickViewProvider staleSeconds={quoteStaleLimit(status.context)} closed={quoteClosed}>
    <div ref={frame} className={`app-shell viewport-layout ${styles.root}${pathname === '/orchestrator' ? ' orchestrator-layout' : ''}`} data-shell="app"
      data-local={local === null ? 'unknown' : String(local === true)}>   {/* T-1051 gate 18 Oct: the nav settles once this is known */}
      <Suspense fallback={null}><SearchReader onSearch={setSearch} /></Suspense>
      <a href="#shell-content" className={styles.skip}>Skip to content</a>
      {/* T-1484: the alert rail is the most urgent area but comes last in tab order; one key press takes focus there */}
      <a href="#shell-alerts" className={styles.skip}>Skip to alerts</a>
      <div className={styles.main}>
        <Strip pages={pages} tabs={tabs} now={now} refreshedAt={refreshedAt} statusAt={status.at} pollMs={status.pollMs} busy={status.busy}
          onRefresh={() => requestRefresh('shell')} learn={learn} onLearn={toggleLearn} density={density} onDensity={chooseDensity}
          onHelp={() => setHelp((open) => !open)} onTour={() => setTour((open) => !open)} version={status?.machine?.build || 'not read yet'}
          pageMenuOpen={pageMenuOpen} onPageMenu={() => setPageMenuOpen((open) => !open)} />
        <div className={`app-content ${styles.appContent}`}>
          {/* T-1666: the app's ONE drawer (every page's drawers, the quick view) is drawn here, over the page area */}
          <DrawerProvider idle={false}>
          <div ref={content} id="shell-content" tabIndex={-1} data-page-title={hideTitle ? 'strip' : 'page'} className={`content-wrap ${styles.content}${hideTitle ? ` ${styles.hideTitle}` : ''}`}>
            {children}
          </div>
          <CardGuide pathname={pathname} />
          <ContractQuickViewDrawer />
          </DrawerProvider>
        </div>
      </div>
      <div className={styles.rail} data-testid="shell-rail">
        <MarketPanel status={status} now={now} risk={risk} learn={learn} />
        <GlobalAlerts pathname={pathname} readOnly={status.machine?.readOnly} risk={openRiskView(risk.data, risk)}
          help={(className) => <PageHelp pathname={pathname} className={className} />} />
      </div>
      {pageMenuOpen ? (
        <div id="shell-pages" ref={pagesBox} className={styles.pageMenu} role="dialog" aria-modal="true" aria-label="Pages">
          <div className={styles.sheetHead}>
            <strong>Pages</strong>
            <button type="button" className={styles.sheetClose} onClick={close}>Close</button>
          </div>
          <ul className={styles.moreItems}>
            {menuItems.map((item) => <li key={item.href}><Link href={item.href} prefetch={false} className={item.sub ? `${styles.sheetLink} ${styles.sheetSub}` : styles.sheetLink} onClick={close}>{item.label}</Link></li>)}
          </ul>
        </div>
      ) : null}
      {help ? (
        <div ref={helpBox} className={styles.help} role="dialog" aria-label="Keyboard shortcuts">
          <strong>Keyboard</strong>
          <dl>{HELP.map(([k, d]) => <div key={k}><dt><kbd>{k}</kbd></dt><dd>{d}</dd></div>)}</dl>
          <p className={styles.dim}>Shortcuts are ignored while you type in a field. They do not reach inside the Desk frame.</p>
          <button type="button" className={styles.btn} onClick={() => setHelp(false)}>Close</button>
        </div>
      ) : null}
      {tour ? (
        <div ref={tourBox} className={styles.help} role="dialog" aria-label="Tour of the screen">
          <strong>Tour of the screen</strong>
          <ol className={styles.tour}>{TOUR.map(([h, text]) => <li key={h}><b>{h}.</b> {text}</li>)}</ol>
          <button type="button" className={styles.btn} onClick={() => setTour(false)}>Close</button>
        </div>
      ) : null}
    </div>
    </ContractQuickViewProvider>
  );
}
