// The Charts page's left menu (components/ui/SideNav + one SideSection per list, shared with the Desk and Trades): My
// trades, Manual watch (with Add / Remove), Tonight's list, Research rules fired today (./rail-model). Each list is
// held still while the pointer or focus is on the menu, so a row never moves under a click. Presentational.
import {useEffect, useState} from 'react';
import EmptyState from '@/components/ui/EmptyState';
import {SideNav, sideActive} from '@/components/ui/SideNav';
import SideSection from '@/components/ui/SideSection';
import {plain} from '@/lib/plain-words';
import {usePageHelpLines} from '@/components/ui/use-page-help';
import {MANUAL_WATCH_ID, MY_TRADES_ID} from './rail-model';
import styles from './LiveChart.module.css';

/** Owner 10 Nov 2026 (too many ?): the manual watch's line is in About this page, not behind a ? of its own. */
export const MANUAL_WATCH_HELP = {title: 'Manual watch', help: 'Saved on this browser only; watching is never approval.'};
const RAIL_HELP = [MANUAL_WATCH_HELP];

export function ChartRail({sections, selectedKey, onSelect, currentWatchItem, manualWatchMessage, onAddCurrentToWatch, onRemoveFromWatch}) {
  const [held, setHeld] = useState(null);
  usePageHelpLines('chart:rail', RAIL_HELP);
  const shown = held || sections;
  // a held menu still takes your own watch-list change at once
  useEffect(() => { setHeld(h => {
    if (!h) return null;
    const live = sections.find(s => s.id === MANUAL_WATCH_ID);
    return live && h.find(s => s.id === MANUAL_WATCH_ID)?.items !== live.items ? h.map(s => (s.id === MANUAL_WATCH_ID ? live : s)) : h;
  }); }, [sections]);
  const [opened, setOpened] = useState({});
  const isOpen = sec => (opened[sec.id] ?? Boolean(sec.open));
  const rows = list => <ul className={styles.railList}>
    {list.map(it => (
      <li key={it.key}>
        <button type="button" className={`ui-side-item ${styles.railItem}`} {...sideActive(selectedKey === it.key)} onClick={() => onSelect(it)}>
          <span className={styles.railLabel}>{it.label}</span>
          {it.sub ? <small className={styles.dim} title={plain(it.sub).title}>{plain(it.sub).text}</small> : null}
        </button>
        {it.kind === 'watch' ? <button type="button" className={styles.watchRemove} aria-label={`Remove ${it.label} from manual watch`} onClick={() => onRemoveFromWatch(it.key)}>Remove</button> : null}
      </li>
    ))}
  </ul>;
  const section = sec => (
    <SideSection key={sec.id} as="section" className={styles.railSection} data-rail={sec.id} data-open={isOpen(sec) ? 'true' : undefined}
      data-state={sec.error ? 'unreadable' : sec.loading ? 'loading' : undefined}
      title={sec.title} open={isOpen(sec)} onToggle={() => setOpened(o => ({...o, [sec.id]: !isOpen(sec)}))} headTestid="rail-head" foldCount={null}
      count={sec.loading || sec.error ? null : <span>{sec.items.length}</span>}>
      {sec.note ? <p className={styles.dim} data-rail-note="">{sec.note}</p> : null}
      {sec.items.length === 0 ? (sec.id === MY_TRADES_ID
        // My trades reads first: its reading, empty and failed lines take one row's height, so a leg arriving moves nothing
        ? <div className={`ui-side-item ${styles.railItem}`} role="status" data-testid={sec.error ? 'rail-problem' : undefined}>
          <span className={sec.error ? styles.reason : styles.railLabel}>{sec.empty}</span><small className={styles.dim}>{' '}</small></div>
        : <EmptyState title={sec.empty} today />) : rows(sec.items)}
      {sec.id === MANUAL_WATCH_ID ? <div className={styles.watchTools} data-testid="manual-watch-tools">
        {/* drawn from the first paint (disabled until a chart is chosen) so its arrival never moves the menu */}
        <button type="button" className={styles.btn} onClick={onAddCurrentToWatch} disabled={!currentWatchItem}>Add this chart</button>
        {manualWatchMessage ? <span className={styles.dim} role="status">{manualWatchMessage}</span> : null}
      </div> : null}
    </SideSection>
  );
  return (
    <SideNav label="Symbols" className={`${styles.rail} ${styles.side} ui-side-scroll`} data-side="rail"
      onPointerEnter={() => setHeld(h => h || sections)} onPointerLeave={e => { if (!e.currentTarget.contains(document.activeElement)) setHeld(null); }}
      onFocusCapture={() => setHeld(h => h || sections)} onBlurCapture={e => { if (!e.currentTarget.contains(e.relatedTarget)) setHeld(null); }}>
      {shown.map(section)}
    </SideNav>
  );
}
