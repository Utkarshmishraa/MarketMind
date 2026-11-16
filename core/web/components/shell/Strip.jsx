'use client';
// T-1399 (T-1394 section 2; owner 22 Oct 19:05 "make sure we are not removing time from header"): the ONE header line,
// top-h tall: the pages (T-2117: icon + short label; the long description is the tooltip) and this page's tabs (after a
// divider) in ONE swiping row (T-3410, owner 12 Nov 2026; the app's name is the browser tab's title, not a header item) ·
// right end: the IST clock (HH:MM; the refresh age on hover, amber when the status read is stale), the
// Refresh icon, the alert icon (T-2116: the count of open alerts, critical highlighted; it opens and closes the alerts
// rail) and the ? menu (About this page, Help, Tour, Learn mode, Density, version). Owner 4 Nov 2026: the app's status
// chips (session, Kite, data, ready, open risk: StatusChips.jsx, the `chips` slot) sit here once, just before the clock;
// the index prices stay in the Market strip under the header (T-2507: the ? menu also says No orders, a fixed fact).
// Pure props, so it is tested with fixed inputs. Read-only: nothing here changes a mode, an approval, a setting or an order.
import Link from 'next/link';
import {Suspense, lazy, useEffect, useRef, useState} from 'react';
import {istClock, istDateWeekday, refreshedAgo, timestampAge} from '@/lib/ist-format';
import {LAYOUT} from '@/lib/ui-layout.js';
import PageBar from '../ui/PageBar';
import Icon from '../ui/Icon';
import Popover, {useDismiss} from '../ui/Popover';
import {alertButtonView} from '@/lib/ui-core/rail.js';
import {alertsChipView, alertsHref} from '../alerts-global/alert-count';
import {useSoundToggle} from '../alerts-global/sound-toggle';
import AlertHistory from '../alerts-global/AlertHistory';
import {foldTabs} from './nav';
import styles from './Shell.module.css';

// T-2524: the ? menu's items (with the plain-words map for the version) load when the menu first opens
const HelpMenuBody = lazy(() => import('./HelpMenuBody'));

/** From this many page tabs the header draws its links and tabs tight at the 1366 breakpoint (T-1561). */
export const TIGHT_HEADER_TABS = 7;
/** ...or from this many characters of tab labels (Backtest: five long labels overflowed 1366 by 99 px, 80d7ae9d gate). */
export const TIGHT_HEADER_CHARS = 40;

/** "11:42" and "Thu 8 Oct" in IST (HH:MM: layout.json header.clock.format). */
export function istHeaderClock(now) {
  if (!Number.isFinite(now)) return {time: '', day: ''};
  return {time: istClock(now, false), day: istDateWeekday(now) || ''};
}

/** The clock's hover text and its stale flag: the age of the last status read (stale after 3 polls missed). */
export function clockView(now, refreshedAt, statusAt, pollMs) {
  const c = istHeaderClock(now);
  const last = Math.max(Number(refreshedAt) || 0, Number(statusAt) || 0) || null;
  const ago = last && Number.isFinite(now) ? refreshedAgo(last, now) : 'not refreshed yet';
  const skew = last && Number.isFinite(now) ? timestampAge(last, now).title || '' : '';   // T-806: a stamp ahead of this clock is explained
  const stale = Boolean(Number.isFinite(now) && statusAt && now - statusAt > 3 * pollMs);
  return {...c, stale, title: c.time ? `${c.time} IST · ${c.day} · ${ago}${stale ? ' · status not read for over 3 polls' : ''}${skew ? ` · ${skew}` : ''}` : '', ago: skew ? `${ago} · ${skew}` : ago};
}

function HelpMenu({learn, onLearn, density, onDensity, onAbout, onHelp, onTour, version}) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null), button = useRef(null);
  useDismiss(open, () => setOpen(false), [ref], button);   // the shared popover behaviour (Esc, a click outside, focus back)
  const pick = (fn) => () => { fn(); setOpen(false); };
  return (
    <div className={styles.menuWrap} ref={ref}>
      <button type="button" ref={button} className={`${styles.iconBtn} ui-plain`} data-control="menu" aria-haspopup="menu" aria-expanded={open} aria-controls="shell-help-menu"
        aria-label="Help menu" title="About this page · Help · Tour · Learn mode · Density · version" onClick={() => setOpen((x) => !x)}>?</button>
      {open ? (
        <div id="shell-help-menu" className={styles.menu} role="menu" aria-label="Help and display">
          <Suspense fallback={<span className={styles.menuNote} role="status">Loading…</span>}>
            <HelpMenuBody learn={learn} onLearn={onLearn} density={density} onDensity={onDensity} pick={pick}
              onAbout={onAbout} onHelp={onHelp} onTour={onTour} version={version} />
          </Suspense>
        </div>
      ) : null}
    </div>
  );
}

/** Owner 16 Nov 2026 (one job per alert surface, components/alerts-global/surfaces.js): the bell. Its number is the
 *  unread count (what needs you, critical highlighted); it opens today's history (AlertHistory: by time, each alert's
 *  state now, filters by kind), never the live list (that is the Live button's rail). T-3092 / T-3410: blocked audio is
 *  said in sight ON the bell (its sound mark and its name); any click on the page lets the browser play it. */
export function AlertsButton({alerts, seenAt = null, onOpenAlert = () => {}}) {
  const b = alertButtonView(alerts, false);
  const sound = useSoundToggle();
  const muted = sound.attached && sound.state === 'blocked';
  // T-2507: "1 new since 10:42" (arrived after this viewer last looked) rides on the bell
  const fresh = alertsChipView(alerts, seenAt).fresh;
  const words = [fresh, muted ? 'sound waits for one click on the page' : ''].filter(Boolean);
  const label = [`Today's alerts (${b.label.replace(/^Open alerts \(|\)$/g, '')})`, ...words].join(' · ');
  const title = `Today's alerts by time: ${b.title.replace(/^Alerts: /, '').replace(/ Click to open the alert list\.$/, '')}${words.length ? ` ${words.join('. ')}.` : ''}`;
  return (
    <Popover label={label} title={title} id="shell-bell" role="dialog" align="end" width={360} triggerClassName={`${styles.iconBtn} ${styles.alertsBtn} ui-plain`}
      triggerProps={{'data-control': 'bell', 'data-testid': 'alerts-button', 'data-tone': b.tone, 'data-fresh': fresh ? 'true' : undefined, 'data-sound': muted ? 'blocked' : undefined}}
      trigger={<>
        <Icon name="bell" size={14} />
        <span className={styles.alertsCount} data-testid="alerts-button-count" data-zero={b.count ? undefined : 'true'}>{b.count || '0'}</span>
        <span className={styles.alertsCrit} data-testid="alerts-button-critical" data-zero={b.critText ? undefined : 'true'} aria-hidden="true">{b.critText || '0'}</span>
        {muted ? <span className={styles.soundMark} data-testid="alerts-sound-blocked" aria-hidden="true"><Icon name="sound" size={12} /></span> : null}
      </>}>
      {(close) => <AlertHistory rows={alerts?.history || []} state={alerts?.state} onOpen={(row) => { close(); onOpenAlert(row); }} />}
    </Popover>
  );
}

/** Owner 16 Nov 2026: the Live button opens and closes the alerts rail, the live working list (what needs you now).
 *  T-1261: data-focus = the Desk card its click opens (/ideas?focus=<id>), none while nothing waits. */
export function LiveButton({alerts, open, onClick}) {
  const n = Math.max(0, Number(alerts?.open) || 0);
  const what = n ? `${n} need${n === 1 ? 's' : ''} you now` : 'nothing needs you now';
  return (
    <button type="button" className={`${styles.iconBtn} ${styles.alertsBtn} ui-plain`} data-control="alerts" data-testid="live-button"
      data-focus={alerts?.focus ? alertsHref(alerts.focus) : undefined} data-tone={Number(alerts?.critical) ? 'crit' : n ? 'watch' : 'info'}
      aria-expanded={open} aria-controls="shell-rail" aria-label={`${open ? 'Close' : 'Open'} the live list (${what})`}
      title={`Live list: ${what}. Click to ${open ? 'close' : 'open'} it.`} onClick={onClick}>
      <Icon name="list" size={14} />
      <span className={styles.alertsCount} data-testid="live-button-count" data-zero={n ? undefined : 'true'}>{n || '0'}</span>
    </button>
  );
}

/**
 * UI refinement X14 (review of 16 Nov 2026, 375 px: the page links ran to 486 px so News, Research, AI and System were
 * off screen, the tabs to 617 px and the open tab scrolled out of view): on a phone (the one phone query; Shell.module.css)
 * the header row is two menus instead of the swiping links: "Pages" names the open page and lists all of them, and the
 * page's tabs are one menu that names the open tab and lists every tab (folded ones too). Every page and tab is one tap
 * away and always in view. Outside the phone these are hidden and the one row of links stays.
 */
export function PhoneNav({pages = [], tabs = []}) {
  const page = pages.find((p) => p.active) || null;
  const tab = tabs.find((t) => t.active) || tabs[0] || null;
  const links = (list, close) => list.filter((x) => !x.held).map((x) => (
    <Link key={x.href} href={x.href} prefetch={false} role="menuitem" aria-current={x.active ? 'page' : undefined} title={x.desc || x.title || undefined} onClick={close}>{x.label}</Link>));
  return (
    <div className={styles.phoneNav} data-testid="phone-nav">
      <Popover label={`Pages: ${pages.filter((p) => !p.held).map((p) => p.label).join(', ')}`} title="Every page" id="phone-pages"
        trigger={<>{page ? page.label : 'Pages'} ▾</>} triggerClassName={`${styles.phoneBtn} ui-plain`} panelClassName="ui-tab-menu" role="menu" align="start" width={220}
        triggerProps={{'data-testid': 'phone-pages', 'aria-haspopup': 'menu'}}>
        {(close) => links(pages, close)}
      </Popover>
      {tabs.length > 1 ? (
        <Popover label={`This page's tabs: ${tabs.filter((t) => !t.held).map((t) => t.label).join(', ')}`} title="This page's tabs" id="phone-tabs"
          trigger={<>{tab ? tab.label : 'Tabs'} ▾</>} triggerClassName={`${styles.phoneBtn} ui-plain`} panelClassName="ui-tab-menu" role="menu" align="start" width={220}
          triggerProps={{'data-testid': 'phone-tabs', 'aria-haspopup': 'menu'}}>
          {(close) => links(tabs, close)}
        </Popover>
      ) : null}
    </div>
  );
}

/**
 * pages: [{href, label, active, icon, desc}], tabs: page tabs ({href, label, active}), control: one page control or null.
 * alerts: the Alert box's summary ({open, critical, state, times, history}); seenAt: when this viewer last opened the
 * rail; railOpen / onAlerts: the live list (the alerts rail); onOpenAlert(row): a bell entry was opened. chips: the status chips (StatusChips), drawn once just before the clock.
 */
export default function Strip({pages, tabs, control = null, now, refreshedAt, statusAt, pollMs, busy, onRefresh, learn, onLearn,
  density, onDensity, onAbout = () => {}, onHelp, onTour, version, alerts = null, seenAt = null, railOpen = false, onAlerts = () => {}, onOpenAlert = () => {}, chips = null}) {
  const pagesNav = useRef(null);
  // the current page and the list (T-1953: held owner-only links appear in place once the role arrives)
  const pagesKey = [...pages, ...(tabs || [])].map((page) => (page.active ? `[${page.href}]` : page.href)).join(' ');
  // T-1940: where the one row swipes, the current page (T-3410: its open tab, which follows it) is brought into view. Only
  // the row's own scrollLeft moves: scrollIntoView also moved Chrome's sequential focus start to that link, so the first
  // Tab skipped "Skip to content".
  useEffect(() => {
    const nav = pagesNav.current, link = nav ? [...nav.querySelectorAll('[aria-current="page"]')].pop() : null;
    if (!nav || !link) return;
    const box = nav.getBoundingClientRect(), r = link.getBoundingClientRect();
    if (r.left < box.left) nav.scrollLeft -= box.left - r.left;
    else if (r.right > box.right) nav.scrollLeft += r.right - box.right;
  }, [pagesKey]);
  const clock = clockView(now, refreshedAt, statusAt, pollMs);
  // The clock tooltip carries the last-read age; the top bar has no duplicate "Updated" stamp.
  // T-1561: a page with many tabs (System has seven since Storage) needs tighter padding at 1366.
  // It draws the header's links and tabs with tighter padding instead (Shell.module.css, 1366 breakpoint only): every tab
  // stays visible on one line. Decided from the tab count, so the server-rendered header is already tight and nothing
  // shifts at hydration (not a layout.json value: that file is frozen until the owner approves a change, T-1395).
  // T-2574: the tabs that do not fit the row (layout.json header.tabChars) are in its More menu
  const {shown, more} = foldTabs(tabs);
  const tight = shown.length + (more.length ? 1 : 0) >= TIGHT_HEADER_TABS || shown.reduce((n, t) => n + String(t.label || '').length, 0) >= TIGHT_HEADER_CHARS;
  return (
    <header className={styles.bar} data-testid="shell-header" data-fit={tight ? 'tight' : undefined} data-tabs={(tabs || []).length > 1 ? 'true' : 'false'}>
      {/* T-3410 (owner 12 Nov 2026): the pages and this page's tabs share ONE row (data-testid="shell-navs"): it never wraps;
          where the window is too narrow for every link it swipes sideways (no bar drawn). The app's name is the browser
          tab's title, not a header item. */}
      <div ref={pagesNav} className={styles.navs} data-testid="shell-navs">
        <nav className={styles.nav} aria-label="Pages">
          {pages.map((p) => (p.held
            // T-1953: an owner-only page while the role is unknown: its space is kept, nothing shows, nothing to click
            ? <span key={p.href} className={styles.link} data-held="role" aria-hidden="true" aria-current={p.active ? 'page' : undefined}>{p.icon ? <Icon name={p.icon} size={14} /> : null}<span>{p.label}</span></span>
            : <Link key={p.href} href={p.href} prefetch={false} className={styles.link} aria-current={p.active ? 'page' : undefined} aria-label={p.label} title={p.desc || undefined}>
                {p.icon ? <Icon name={p.icon} size={14} /> : null}<span>{p.label}</span></Link>
          ))}
        </nav>
        <PageBar tabs={shown} more={more} control={control} label="This page's tabs" />
      </div>
      <PhoneNav pages={pages} tabs={tabs || []} />
      {/* the chips and the clock group stay together at the row's end */}
      <div className={styles.tail}>
        {chips}
        <span className={styles.end} data-testid="shell-header-end" data-order={LAYOUT.header.end.join(' ')}>
          {/* a fixed-width placeholder until the clock starts, so the header never shifts on load */}
          <time className={styles.clock} data-chip="clock" data-stale={clock.stale ? 'true' : undefined}
            dateTime={Number.isFinite(now) ? new Date(now).toISOString() : undefined} title={clock.title} aria-label={clock.title || 'IST clock'}>
            {clock.time || '--:--'}
          </time>
          <button type="button" className={`${styles.iconBtn} ui-plain`} data-control="refresh" onClick={onRefresh} disabled={busy}
            aria-label="Refresh this page's data (read-only)" title={`Refresh · ${clock.ago}. Re-reads this page's data and the status. Read-only: nothing is changed.`}>
            <Icon name="refresh" size={14} />
          </button>
          <LiveButton alerts={alerts} open={railOpen} onClick={onAlerts} />
          <AlertsButton alerts={alerts} seenAt={seenAt} onOpenAlert={onOpenAlert} />
          <HelpMenu learn={learn} onLearn={onLearn} density={density} onDensity={onDensity} onAbout={onAbout} onHelp={onHelp} onTour={onTour} version={version} />
        </span>
      </div>
    </header>
  );
}
