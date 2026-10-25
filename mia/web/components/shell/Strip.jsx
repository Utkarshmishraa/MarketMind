'use client';
// T-1399 (T-1394 section 2; owner 22 Oct 19:05 "make sure we are not removing time from header"): the ONE header line,
// top-h tall, content width only: name · the 8 pages · this page's tabs (after a divider) · right end: the IST clock
// (HH:MM; the refresh age on hover, amber when the status read is stale), the Refresh icon and the ? menu (Help, Tour,
// Learn mode, Density, version). No status, no prices, no money here: those live only in the Market & status panel.
// Pure props, so it is tested with fixed inputs. Read-only: nothing here changes a mode, an approval, a setting or an order.
import Link from 'next/link';
import {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {istClock, istDateWeekday, refreshedAgo, timestampAge} from '@/lib/ist-format';
import {LAYOUT} from '@/lib/ui-layout.js';
import PageBar from '../ui/PageBar';
import Icon from '../ui/Icon';
import {useDismiss} from '../ui/Popover';
import styles from './Shell.module.css';
import {plainText} from '@/lib/plain-words';

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

/** From this many page tabs the header draws its links and tabs tight at the 1366 breakpoint (T-1561). */
export const TIGHT_HEADER_TABS = 7;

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
  // '--:--' until the first read keeps the header's width (no shift when the time arrives), like the clock
  const updated = last && Number.isFinite(now) ? istClock(last, false) : '--:--';
  return {...c, updated, stale, title: c.time ? `${c.time} IST · ${c.day} · ${ago}${stale ? ' · status not read for over 3 polls' : ''}${skew ? ` · ${skew}` : ''}` : '', ago: skew ? `${ago} · ${skew}` : ago};
}

function HelpMenu({learn, onLearn, density, onDensity, onHelp, onTour, version}) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null), button = useRef(null);
  useDismiss(open, () => setOpen(false), [ref], button);   // the shared popover behaviour (Esc, a click outside, focus back)
  const pick = (fn) => () => { fn(); setOpen(false); };
  return (
    <div className={styles.menuWrap} ref={ref}>
      <button type="button" ref={button} className={`${styles.iconBtn} ui-plain`} data-control="menu" aria-haspopup="menu" aria-expanded={open} aria-controls="shell-help-menu"
        aria-label="Help menu" title="Help · Tour · Learn mode · Density · version" onClick={() => setOpen((x) => !x)}>?</button>
      {open ? (
        <div id="shell-help-menu" className={styles.menu} role="menu" aria-label="Help and display">
          <button type="button" className="ui-plain" role="menuitem" data-control="help" onClick={pick(onHelp)}>Help: keyboard shortcuts</button>
          <button type="button" className="ui-plain" role="menuitem" data-control="tour" onClick={pick(onTour)}>Tour of the screen</button>
          <button type="button" className="ui-plain" role="menuitemcheckbox" aria-checked={learn} data-control="learn" onClick={onLearn}
            title="Learn mode: plain-words notes on what the Market panel says">Learn mode {learn ? 'ON' : 'OFF'}</button>
          <div className={styles.menuRow} role="group" aria-label="Display density" data-control="density">
            <span>Density</span>
            <button type="button" className="ui-plain" aria-pressed={density === 'comfort'} onClick={() => onDensity('comfort')} title="Comfort: larger rows">Comfort</button>
            <button type="button" className="ui-plain" aria-pressed={density === 'compact'} onClick={() => onDensity('compact')} title="Compact: denser rows">Compact</button>
          </div>
          <span className={styles.menuVersion} role="none" data-testid="marketmind-version" aria-label={`Version ${version}`} title={`Version ${version}`}>Version {plainText(version)}</span>
        </div>
      ) : null}
    </div>
  );
}

/**
 * pages: [{href, label, active}], tabs: page tabs ({href, label, active}), control: one page control or null.
 */
export default function Strip({pages, tabs, control = null, now, refreshedAt, statusAt, pollMs, busy, onRefresh, learn, onLearn,
  density, onDensity, onHelp, onTour, version, pageMenuOpen, onPageMenu}) {
  const clock = clockView(now, refreshedAt, statusAt, pollMs);
  // T-1445: the quiet "Updated HH:MM" is shown where the header has room. A page with many tabs at 1366 (Backtest, System)
  // has none: it is left out before paint (never a second row, never a shift), and the same time stays in the clock's tooltip.
  const barRef = useRef(null);
  const [room, setRoom] = useState(true);
  // shown only after mount: the server-rendered header has no "Updated", so hydration never removes it again (CLS)
  const [mounted, setMounted] = useState(false);
  useEffect(() => { setMounted(true); }, []);
  const shape = `${pages.map((x) => x.href).join(',')}|${(tabs || []).map((x) => x.href).join(',')}|${control ? 1 : 0}`;
  useIsoLayoutEffect(() => { setRoom(true); }, [shape]);
  useIsoLayoutEffect(() => {
    const el = barRef.current;
    if (room && el && el.scrollWidth > el.clientWidth + 1) setRoom(false);
  });
  useEffect(() => {
    const again = () => setRoom(true);
    window.addEventListener('resize', again);
    return () => window.removeEventListener('resize', again);
  }, []);
  // T-1561: a page with many tabs (System has seven since Storage) does not fit the 1366 header even without "Updated".
  // It draws the header's links and tabs with tighter padding instead (Shell.module.css, 1366 breakpoint only): every tab
  // stays visible on one line. Decided from the tab count, so the server-rendered header is already tight and nothing
  // shifts at hydration (not a layout.json value: that file is frozen until the owner approves a change, T-1395).
  const tight = (tabs || []).length >= TIGHT_HEADER_TABS;
  return (
    <header ref={barRef} className={styles.bar} data-testid="shell-header" data-fit={tight ? 'tight' : undefined}>
      <b className={styles.brand} data-testid="shell-brand">MarketMind</b>
      <nav className={styles.nav} aria-label="Pages">
        {pages.map((p) => (
          <Link key={p.href} href={p.href} prefetch={false} className={styles.link} aria-current={p.active ? 'page' : undefined}>{p.label}</Link>
        ))}
      </nav>
      <PageBar tabs={tabs} control={control} label="This page's tabs" updated={mounted && room ? clock.updated : ''} />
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
        <HelpMenu learn={learn} onLearn={onLearn} density={density} onDensity={onDensity} onHelp={onHelp} onTour={onTour} version={version} />
        <button type="button" className={`${styles.pageMenuButton} ui-plain`} data-page-menu aria-expanded={pageMenuOpen}
          aria-controls="shell-pages" aria-label="Open page menu" onClick={onPageMenu}>Pages</button>
      </span>
    </header>
  );
}
