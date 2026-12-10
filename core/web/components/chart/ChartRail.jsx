// The Charts page's left menu (components/ui/SideNav + one SideSection per list, shared with the Desk and Trades): My
// trades, Manual watch (with Add / Remove), the next session's lists, Research signals (./rail-model; one row per rule x name, a page at a time). Each list is
// held still while the pointer or focus is on the menu, so a row never moves under a click. Presentational.
import {useEffect, useState} from 'react';
import EmptyState from '@/components/ui/EmptyState';
import {SideNav, sideActive} from '@/components/ui/SideNav';
import SideSection from '@/components/ui/SideSection';
import {plain} from '@/lib/plain-words';
import {usePageHelpLines} from '@/components/ui/use-page-help';
import {MANUAL_WATCH_ID, MY_TRADES_ID} from './rail-model';
import {SIDE_WORDS} from '@/lib/chart-evening-lists';
import styles from './LiveChart.module.css';

/** Owner 10 Nov 2026 (too many ?): the manual watch's line is in About this page, not behind a ? of its own. */
export const MANUAL_WATCH_HELP = {title: 'Manual watch', help: 'Saved on this browser only; watching is never approval.'};
const RAIL_HELP = [MANUAL_WATCH_HELP];

/** UI WP-2 (spec CH5, review 16 Nov: the list rows were 25-word lines and a 20-word rule name repeated on 10 rows): a
 *  list row is its name and ONE chip (its side in plain words); every other fact is the row's tooltip. Other rows (your
 *  trades, manual watch) keep their short line. */
export function railRowFace(it) {
  if (it.kind !== 'list') return {name: it.label, chip: '', line: it.sub || ''};
  const [name, side = ''] = String(it.label || '').split(' · ');
  return {name, chip: SIDE_WORDS[side] || side, line: ''};
}

/** The rows in order with a heading before each run of rows of one group (a rule's title); rows without a group as they are. */
export function railGroups(items) {
  const out = [];
  for (const it of items) {
    const last = out[out.length - 1];
    if (last && last.group === (it.group || '')) last.items.push(it);
    else out.push({group: it.group || '', title: it.groupTitle || '', signals: it.groupSignals || 0, items: [it]});
  }
  return out;
}

/** T-3813 (owner 17 Nov 2026: the research list printed 4,105 rows): a group shows this many rows, then a button shows
 *  the next page of it. */
export const RAIL_PAGE = 8;
/** A group heading: its name and how many names (and signals, when more) it holds. */
export function groupHeading(g) {
  const n = g.items.length;
  const names = `${n.toLocaleString('en-IN')} name${n === 1 ? '' : 's'}`;
  return `${g.group} · ${g.signals > n ? `${names}, ${g.signals.toLocaleString('en-IN')} signals` : names}`;
}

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
  const [pages, setPages] = useState({});
  const rows = (secId, items) => railGroups(items).map(g => {
    const gid = `${secId}|${g.group || g.items[0].key}`;
    const shownN = g.group ? Math.min(g.items.length, RAIL_PAGE * (pages[gid] || 1)) : g.items.length;
    const more = Math.min(RAIL_PAGE, g.items.length - shownN);
    return <ul key={gid} className={styles.railList} aria-label={g.group || undefined}>
    {g.group ? <li className={styles.dim} data-rail-group="" title={g.title && g.title !== g.group ? g.title : undefined}>{groupHeading(g)}</li> : null}
    {g.items.slice(0, shownN).map(it => { const face = railRowFace(it); return (
      <li key={it.key}>
        <button type="button" className={`ui-side-item ${styles.railItem}`} {...sideActive(selectedKey === it.key)} onClick={() => onSelect(it)}
          title={it.kind === 'list' && it.sub ? plain(it.sub).text : undefined}>
          <span className={styles.railLabel}>{face.name}{face.chip ? <> <span className="ui-chip" data-testid="rail-chip">{face.chip}</span></> : null}</span>
          {face.line ? <small className={styles.dim} title={plain(face.line).title}>{plain(face.line).text}</small> : null}
        </button>
        {it.kind === 'watch' ? <button type="button" className={styles.watchRemove} aria-label={`Remove ${it.label} from manual watch`} onClick={() => onRemoveFromWatch(it.key)}>Remove</button> : null}
      </li>); })}
    {more > 0 ? <li><button type="button" className={styles.btn} data-testid="rail-more"
      onClick={() => setPages(p => ({...p, [gid]: (p[gid] || 1) + 1}))}>Show {more} more{g.items.length - shownN > more ? ` of ${(g.items.length - shownN).toLocaleString('en-IN')}` : ''}</button></li> : null}
  </ul>;
  });
  const section = sec => (
    <SideSection key={sec.id} as="section" className={styles.railSection} data-rail={sec.id} data-open={isOpen(sec) ? 'true' : undefined}
      data-state={sec.error ? 'unreadable' : sec.loading ? 'loading' : undefined}
      title={sec.title} open={isOpen(sec)} onToggle={() => setOpened(o => ({...o, [sec.id]: !isOpen(sec)}))} headTestid="rail-head" foldCount={null}
      count={sec.loading || sec.error || !sec.items.length ? null : <span>{sec.items.length.toLocaleString('en-IN')}</span>}>
      {sec.note ? <p className={styles.dim} data-rail-note="">{sec.note}</p> : null}
      {sec.items.length === 0 ? (sec.id === MY_TRADES_ID
        // My trades reads first: its reading, empty and failed lines take one row's height, so a leg arriving moves nothing
        ? <div className={`ui-side-item ${styles.railItem}`} role="status" data-testid={sec.error ? 'rail-problem' : undefined}>
          <span className={sec.error ? styles.reason : styles.railLabel}>{sec.empty}</span><small className={styles.dim}>{' '}</small></div>
        : <EmptyState title={sec.empty} today />) : rows(sec.id, sec.items)}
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
