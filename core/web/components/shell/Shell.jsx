'use client';
// The one app shell (T-394, T-1198; T-1399 = T-1394 section 2, owner froze it 22 Oct ~20:50), rendered by app/layout.jsx
// on every page. One layout (T-2116, owner 29 Oct): the top-h header (owner 4 Nov 2026: with the status chips once, next
// to the clock), the thin Market strip directly under it (the index prices: always visible, every width), then the page at the
// full width. The right alerts rail (the one Alert box; its foot: "Checked HH:MM") is
// CLOSED on load on every page and width and opens over the page only from the header's alert icon (count of open
// alerts, critical highlighted); the icon again, Esc, a click outside or a page change close it (lib/ui-core/rail.js).
// It stays mounted while closed, so alerts are still read and sounded; a waiting CRITICAL shows the critical notice
// under the strip and is announced to screen readers from here. No footer: every footer item has a home (owner 22 Oct
// 19:05): the status chips are in the header next to the clock (owner 4 Nov 2026, StatusChips); the clock, Refresh + refreshed time, Help, Tour, Learn, Density and
// version are at the header's right end and in its ? menu; the Other pages links are page tabs. Also here: the page name
// rule, keyboard (skip link, `g` shortcuts, ? help), the UI preferences (density, trusted location).
import Link from 'next/link';
import {usePathname, useRouter, useSearchParams} from 'next/navigation';
import {Suspense, lazy, useCallback, useEffect, useReducer, useRef, useState} from 'react';
import {LAYOUT} from '@/lib/ui-layout';
import {isTrustedAppLocation} from '@/lib/app-access';
import {requestRefresh, MIA_REFRESHED_EVENT} from '@/lib/mia-refresh';
import {useShellStatus} from '@/lib/use-shell-status';
import {useDataset} from '@/hooks/query-core';
import {useAiHidden} from '@/lib/ai-visibility';
import GlobalAlerts from '../alerts-global/GlobalAlerts';
import {ALERT_FOCUS_EVENT, ALERTS_SEEN_KEY, alertsClick} from '../alerts-global/alert-count';
import CardGuide, {PageAbout} from '../CardGuide';
import styles from './Shell.module.css';
import Strip, {SoundSign} from './Strip';
import MarketPanel from './MarketPanel';
import StatusChips, {ChromeSign} from './StatusChips';
import {CLOSED_PHASES, sessionView} from './market-panel';
import {decisionsDownNotice} from './system-health';
import {criticalNotice, ideaNotice, railInitial, railReducer} from '@/lib/ui-core/rail.js';
import {BUILD_NOTICE, buildChanged, buildPlan, loadedBuild} from '@/lib/build-watch';
import {clearChunkFlagWhenHealthy, noteBuilds} from '@/lib/page-crash';
import {soundToggle} from '@/components/alerts-global/sound-toggle';
import {quoteStaleLimit} from '@/lib/ui-core/age.js';
import {breakpointFor} from '@/lib/ui-core/breakpoint.js';
import {ContractQuickViewDrawer, ContractQuickViewProvider} from '../chart/quick-view-context';
import AskLauncher from '../ask/AskLauncher';   // T-2524: the Ask panel and its model load on first use
import {DrawerProvider} from '../ui/Drawer';
import {EmptySessionContext} from '../ui/EmptyState';
import {useDismiss} from '../ui/Popover';
import {tabTitle} from './model';
import {setBaseTitle} from '@/components/alerts-global/tab-title';
import {SHORTCUTS, TESTER_AI, documentTitleFor, isTypingTarget, pageFor, pageTabs, pagesFor, testerPageAllowed} from './nav';
import {readLearn, writeLearn} from './learn';

// T-2524: the tour's steps (the teaching texts) load when the tour opens
const ShellTour = lazy(() => import('./ShellTour'));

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

/** Fixed drawers use the visible page width, preserving the generated layout proportions. T-2078: the phone test is the
 * one window size class (breakpointFor with the height), so a phone held sideways (800 x 384) gets the full-width drawer
 * the CSS phone block gives it (old: portrait width only, the sideways drawer was a desktop fraction of a 384 px screen). */
export function pageDrawerWidths(pageWidth, viewport) {
  const phone = breakpointFor(viewport.width, LAYOUT, viewport.height) === 'phone';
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
      for (const [key, value] of Object.entries({...box, ...pageDrawerWidths(box.width, {width: window.innerWidth, height: window.innerHeight})})) host.style.setProperty(`--shell-content-${key.replace(/[A-Z]/g, letter => `-${letter.toLowerCase()}`)}`, `${value}px`);
      // owner 29 Oct: html/body never scroll; the header + Market strip are fixed above the ONE
      // page scroller (#shell-content). Their measured height, for the main container and anything sized under them.
      host.style.setProperty('--shell-chrome-h', `${box.top}px`);
      // T-2828 (nightly e2e 4 Nov: the open rail's head lay over the header's alert icon): owner 4 Nov the header wraps
      // when the status chips do not fit, and the clock group (with the alert icon) then reaches below the stylesheet's
      // rail top; the rail then starts at the header's measured bottom. Otherwise the stylesheet's --rail-top stands (on a
      // phone the chips' own row stays under the full-width rail: the same box on every page).
      const hdr = host.querySelector('[data-testid="shell-header"]'), end = host.querySelector('[data-testid="shell-header-end"]');
      const railEl = host.querySelector('[data-testid="shell-rail"]');
      host.style.removeProperty('--rail-top');
      const hb = hdr && hdr.getBoundingClientRect(), eb = end && end.getBoundingClientRect();
      const base = (railEl && parseFloat(getComputedStyle(railEl).top)) || LAYOUT.topH;
      if (hb && eb && eb.bottom > base + 0.5) host.style.setProperty('--rail-top', `${Math.round(hb.bottom)}px`);
    };
    const observer = new ResizeObserver(measure);
    observer.observe(surface);
    const header = host.querySelector('[data-testid="shell-header"]');
    if (header) observer.observe(header);
    // T-2975 (t1394-shell at 1920 on /system, 1 run in 12: the rail top stayed 53 px under a header back to one 36 px row):
    // a ResizeObserver answers only at the next rendering step, so for that frame after the header's words or tab fold
    // changed (data landing, the tight fit) the rail top was the old header's. The header's own changes are measured in
    // the same task as React's commit (a mutation observer runs before any later task); the resize observer still covers
    // the viewport and the content box. Only changes that can move the header's rows are watched (not titles).
    const mutations = header ? new MutationObserver(measure) : null;
    mutations?.observe(header, {subtree: true, childList: true, characterData: true, attributes: true,
      attributeFilter: ['class', 'data-fit', 'data-held', 'data-tabs', 'data-zero', 'hidden']});
    window.addEventListener('resize', measure);
    measure();
    return () => { observer.disconnect(); mutations?.disconnect(); window.removeEventListener('resize', measure); };
  }, []);
  const [search, setSearch] = useState('');
  const [trusted, setTrusted] = useState(null);   // null until known: no Log out flash on this PC
  const local = localProp ?? trusted;
  const [density, setDensity] = useState('comfort');
  const status = useShellStatus();
  // open risk for the Market panel: the risk-day dataset (one key and one read for the browser, shared with Trades)
  const riskQuery = useDataset('riskDay');
  const aiHidden = useAiHidden();   // T-1082: the owner's demo switch (no AI links in the menu)
  const risk = {data: riskQuery.data ?? null, loading: riskQuery.isPending, error: riskQuery.error ? riskQuery.error.message : ''};
  const [now, setNow] = useState(null);
  const [help, setHelp] = useState(false);
  const [about, setAbout] = useState(false);   // "About this page" (the ? menu), on every page
  const [tour, setTour] = useState(false);
  const [learn, setLearn] = useState(false);
  const [refreshedAt, setRefreshedAt] = useState(null);
  // T-2116: the alerts rail (closed on every load) and what the Alert box reports while it is closed
  const [rail, railDo] = useReducer(railReducer, LAYOUT.alertsRail.openOnLoad, railInitial);
  const [alerts, setAlerts] = useState({open: 0, critical: 0, state: 'loading', announce: '', focus: null, top: null, times: []});
  const onAlertSummary = useCallback((next) => setAlerts((old) => (old.open === next.open && old.critical === next.critical && old.state === next.state
    && old.announce === next.announce && old.focus === next.focus && old.top?.id === next.top?.id && old.top?.line === next.top?.line && old.idea?.id === next.idea?.id && old.idea?.line === next.idea?.line && old.idea?.count === next.idea?.count && old.idea?.more === next.idea?.more
    && String(old.times) === String(next.times) ? old : next)), []);
  // T-2507 (design 8.4.6): when this viewer last opened the rail, for the strip's "new since HH:MM" (this browser only)
  const [seenAt, setSeenAt] = useState(null);
  useEffect(() => {
    try { const v = Number(window.localStorage.getItem(ALERTS_SEEN_KEY)); if (Number.isFinite(v) && v > 0) setSeenAt(v); } catch { /* storage blocked */ }
  }, []);
  useEffect(() => {
    if (!rail.open) return;
    const at = Date.now();
    setSeenAt(at);
    try { window.localStorage.setItem(ALERTS_SEEN_KEY, String(at)); } catch { /* not remembered */ }
  }, [rail.open]);
  // T-1261 (owner 30 Oct): the icon toggles the rail; opening it with an alert on a Desk card also takes the Desk there
  const onAlerts = () => {
    const click = alertsClick(alerts, rail.open, pathname);
    railDo(click.rail);
    if (click.event) { try { window.dispatchEvent(new CustomEvent(ALERT_FOCUS_EVENT, {detail: {id: click.event}})); } catch { /* the rail still opens */ } }
    else if (click.href) router.push(click.href);
  };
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
  const pages = (tester ? pagesFor('tester', aiHidden) : hold(pagesFor('owner'))).map((p) => ({href: p.href, label: p.label, held: p.held, icon: p.icon, desc: p.desc,
    active: page?.id === p.id || (p.id === TESTER_AI.id && page?.id === 'system')}));
  // the this-PC-only tabs are drawn until the location says otherwise, so the header never grows after load on this PC
  const allTabs = pageTabs(pathname, search, local !== false && !tester, aiHidden);
  const tabs = tester ? allTabs.filter((t) => testerPageAllowed(t.href)) : hold(allTabs);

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
  useEffect(() => { setHelp(false); setTour(false); railDo('route'); }, [pathname]);
  // T-1661 dev perf capture: the page-timing beacon, loaded after the first paint (its own small chunk) only while the
  // switch is on (deploy/ops.conf PERF_CAPTURE_ENABLED -> /api/shell/machine perfCapture; retire: docs/ARCHITECTURE.md section 11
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
  const helpBox = useRef(null), aboutBox = useRef(null), tourBox = useRef(null), railBox = useRef(null);
  // T-2116: the alerts rail closes on a press outside it and on Esc. A drawer, dialog or popover opened from it (the
  // contract quick view) counts as inside; Esc is heard in the bubble phase, so the popover or drawer
  // that handles it first (useDismiss / Drawer stop it) closes alone and the rail stays open.
  useEffect(() => {
    if (!rail.open) return undefined;
    const keep = (target) => target instanceof Element && (railBox.current?.contains(target)
      || Boolean(target.closest('[data-control="alerts"], .ui-drawer, [role="dialog"], [data-popover]')));
    const onDown = (event) => { if (!keep(event.target)) railDo('outside'); };
    const onKey = (event) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      railDo('escape');
      document.querySelector('[data-testid="alerts-button"]')?.focus({preventScroll: true});
    };
    document.addEventListener('pointerdown', onDown, true);
    window.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('pointerdown', onDown, true); window.removeEventListener('keydown', onKey); };
  }, [rail.open]);
  useDismiss(help, () => setHelp(false), [helpBox], '[data-control="menu"]');
  useDismiss(about, () => setAbout(false), [aboutBox], '[data-control="menu"]');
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
  const hideTitle = !KEEP_TITLE.has(pathname);
  // T-1475: the one Contract quick view of the app (opened from any page, the Alert box and the framed Desk)
  const quoteClosed = CLOSED_PHASES.has(sessionView(status, now).id);
  const notice = criticalNotice(alerts, rail.open) || ideaNotice(alerts, rail.open);
  const down = decisionsDownNotice(status);   // T-2132: the front door says decisions (the alert service) is not answering
  // T-3111: a new build went live while this tab stayed open: a hidden tab with no audio running reloads, any other says so
  const firstBuild = useRef('');
  firstBuild.current = loadedBuild(firstBuild.current, status?.machine?.build);
  const staleBuild = buildChanged(firstBuild.current, status?.machine?.build);
  // T-3133: a crash records which build this tab runs and which the server runs; a healthy load ends the one chunk reload's guard
  useEffect(() => { noteBuilds(firstBuild.current, status?.machine?.build); }, [status?.machine?.build]);
  useEffect(() => clearChunkFlagWhenHealthy(), []);
  useEffect(() => {
    if (!staleBuild) return undefined;
    const act = () => {
      const sound = soundToggle.get();
      if (buildPlan({changed: true, hidden: document.hidden, audioRunning: sound.ready && !sound.muted}) === 'reload') window.location.reload();
    };
    act();
    document.addEventListener('visibilitychange', act);
    return () => document.removeEventListener('visibilitychange', act);
  }, [staleBuild]);
  // "Skip to alerts" opens the rail, then takes the focus into the Alert box once it is drawn
  const focusAlerts = useRef(false);
  const skipToAlerts = (event) => { event.preventDefault(); focusAlerts.current = true; railDo('open'); };
  useEffect(() => {
    if (!rail.open || !focusAlerts.current) return;
    focusAlerts.current = false;
    document.getElementById('shell-alerts')?.focus();
  }, [rail.open]);

  return (
    <ContractQuickViewProvider staleSeconds={quoteStaleLimit(status.context)} closed={quoteClosed}>
    <div ref={frame} className={`app-shell viewport-layout ${styles.root}${pathname === '/orchestrator' ? ' orchestrator-layout' : ''}`} data-shell="app"
      data-local={local === null ? 'unknown' : String(local === true)}>   {/* T-1051 gate 18 Oct: the nav settles once this is known */}
      <Suspense fallback={null}><SearchReader onSearch={setSearch} /></Suspense>
      <a href="#shell-content" className={styles.skip}>Skip to content</a>
      {/* T-1484: the alert rail is the most urgent area but comes last in tab order; one key press takes focus there
          (T-2116: it opens the closed rail first) */}
      <a href="#shell-alerts" className={styles.skip} onClick={skipToAlerts}>Skip to alerts</a>
      <div className={styles.main}>
        <Strip pages={pages} tabs={tabs} now={now} refreshedAt={refreshedAt} statusAt={status.at} pollMs={status.pollMs} busy={status.busy}
          onRefresh={() => requestRefresh('shell')} learn={learn} onLearn={toggleLearn} density={density} onDensity={chooseDensity}
          onAbout={() => setAbout((open) => !open)} onHelp={() => setHelp((open) => !open)} onTour={() => setTour((open) => !open)} version={status?.machine?.build || 'not read yet'}
          alerts={alerts} seenAt={seenAt} railOpen={rail.open} onAlerts={onAlerts}
          chips={<StatusChips status={status} now={now} risk={risk} learn={learn} />} />
        <div className={styles.mktSlot}>
          <MarketPanel status={status} now={now} risk={risk} />
          <div className={styles.signs} data-testid="shell-signs"><SoundSign /><ChromeSign access={status?.machine?.access} /></div>
          {/* a waiting CRITICAL is never hidden by the closed rail (owner 29 Oct): one line, it opens the rail. T-2160: it
              lies over the Market & status strip (same height), never over the page: over the page top it covered drawer
              heads and card titles (t1666: Back and card clicks blocked). Its arrival still never moves the page. */}
          {/* T-2132: decisions down outranks the critical notice: no alert can arrive while it does not answer */}
          {down ? (
            <p className={styles.critNotice} role="status" data-testid="decisions-down" title={down.line}>
              <b>{down.text}</b><span>{down.line}</span>
            </p>
          ) : notice ? (
            <button type="button" className={`${styles.critNotice} ui-plain`} data-testid={notice.critical ? 'critical-notice' : 'idea-notice'} data-tone={notice.critical ? 'crit' : 'act'} data-control="alerts"
              aria-controls="shell-rail" aria-expanded={false} onClick={() => railDo('open')} title={notice.line || notice.text}>
              <b>{notice.text}</b>{notice.line ? <span>{notice.line}</span> : null}<span className={styles.critOpen}>Open alerts</span>
            </button>
          ) : staleBuild ? (
            <button type="button" className={`${styles.critNotice} ui-plain`} data-testid="build-notice" data-tone="act" onClick={() => window.location.reload()} title={BUILD_NOTICE.line}>
              <b>{BUILD_NOTICE.text}</b><span>{BUILD_NOTICE.line}</span><span className={styles.critOpen}>{BUILD_NOTICE.action}</span>
            </button>
          ) : null}
        </div>
        <div className={`app-content ${styles.appContent}`}>
          {/* T-1666: the app's ONE drawer (every page's drawers, the quick view) is drawn here, over the page area */}
          <DrawerProvider idle={false}>
          {/* T-1098: every page's empty / waiting state words follow this one session/mode answer */}
          <EmptySessionContext.Provider value={status.session || null}>
          <div ref={content} id="shell-content" tabIndex={-1} data-page-title={hideTitle ? 'strip' : 'page'} className={`content-wrap ${styles.content}${hideTitle ? ` ${styles.hideTitle}` : ''}`}>
            {children}
          </div>
          </EmptySessionContext.Provider>
          <CardGuide pathname={pathname} />
          <ContractQuickViewDrawer />
          </DrawerProvider>
        </div>
      </div>
      {/* the one critical announcement for screen readers (a NEW critical only), outside the rail so a closed rail never mutes it */}
      <div className={styles.sr} data-testid="global-alert-announcer" role="alert" aria-live="assertive">{alerts.announce}</div>
      <div id="shell-rail" ref={railBox} className={styles.rail} data-testid="shell-rail" data-open={rail.open ? 'true' : 'false'}>
        <GlobalAlerts pathname={pathname} readOnly={status.machine?.readOnly} onSummary={onAlertSummary} />
      </div>
      {/* T-2450 (owner D1, 30 Oct): Ask MarketMind, one floating button at the bottom right of every page; it carries the
          page's subject (?symbol=) */}
      <AskLauncher search={search} />
      {about ? (
        <div ref={aboutBox} className={styles.help} role="dialog" aria-label="About this page" data-testid="page-about">
          <PageAbout pathname={pathname} />
          <button type="button" className={styles.btn} onClick={() => setAbout(false)}>Close</button>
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
          <Suspense fallback={<p className={styles.dim} role="status">Loading the tour…</p>}><ShellTour /></Suspense>
          <button type="button" className={styles.btn} onClick={() => setTour(false)}>Close</button>
        </div>
      ) : null}
    </div>
    </ContractQuickViewProvider>
  );
}
