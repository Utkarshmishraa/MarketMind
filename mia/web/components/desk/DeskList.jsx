'use client';
// T-1574: the Desk's list column in React, in two sections, Options then Stocks (equity) (T-2009), each with My trades,
// Ready to take, Watch only, then the footer section Finished (folded by default; T-2111 lanes). Rows, lanes, their order and every word come from the
// Desk's model (desk-model.js buildDesk lanes, rowView, entryLaneView); this file only draws them. Selecting a row never
// reorders the list.
import {useEffect, useRef, useState} from 'react';
import FoldHead from '@/components/ui/FoldHead';
import {useFoldMap} from '@/components/ui/use-viewer-prefs';
import {newestTime} from '@/lib/ui-core/viewer-prefs.js';
import {useDrawer} from '@/components/ui/Drawer';
import {QUICK_VIEW_DRAWER_ID} from '@/components/chart/quick-view-context';
import {DESK_CHART_DRAWER} from './DeskChart';
import {layoutPhase} from '@/lib/poll-cadence';
import {useShellSession} from '@/lib/shell-session';
import {orderedSections, topUrgency, urgencyOf} from '@/lib/urgency';
import {M, V} from './desk-core';
import styles from './Desk.module.css';

// T-1645 (T-1348 port, owner 22 Oct: "we can increase the width of left section"): the drag handle on the list column's
// right edge sets the page template's --list-w on the Desk (drag; arrow keys step 20 px; double-click resets to the
// layout's width). The width is remembered per viewer under the old Desk's key, so both Desks share one choice. The
// narrowest list and the case pane it always leaves are Desk.module.css --desk-listw-min / --desk-case-min-w.
export const LISTW_PREF = 'mia-dv-listw';
export const LISTW_STEP = 20;
export function ListGrip({host}) {
  const px = (name, fallback) => { const v = parseFloat(getComputedStyle(host.current).getPropertyValue(name)); return Number.isFinite(v) ? v : fallback; };
  const clamp = w => { const lo = px('--desk-listw-min', 340); return Math.round(Math.max(lo, Math.min(w, Math.max(lo, window.innerWidth - px('--desk-case-min-w', 640))))); };
  const set = (w, save) => {
    if (!host.current) return;
    if (w == null) host.current.style.removeProperty('--list-w'); else host.current.style.setProperty('--list-w', `${clamp(w)}px`);
    if (save) { try { if (w == null) localStorage.removeItem(LISTW_PREF); else localStorage.setItem(LISTW_PREF, String(clamp(w))); } catch { /* preference only */ } }
  };
  const list = () => host.current?.querySelector('.ui-list')?.getBoundingClientRect();
  // T-1667 (851 px: the case pane squeezed beside the layout's 400 px list): the saved width, else the layout's own, is
  // fitted to the window on load and on every resize, so the list gives way to the case pane down to its narrowest
  useEffect(() => {
    const fit = () => {
      if (!host.current) return;
      let v = null;
      try { v = Number(localStorage.getItem(LISTW_PREF)); } catch { v = null; }
      if (Number.isFinite(v) && v > 0) { set(v, false); return; }
      host.current.style.removeProperty('--list-w');
      const base = px('--list-w', 0);
      if (base > 0 && clamp(base) !== Math.round(base)) set(base, false);
    };
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const onPointerDown = ev => {
    const box = list();
    if (!box) return;
    ev.preventDefault();
    const grip = ev.currentTarget;
    grip.setPointerCapture?.(ev.pointerId);
    const move = e => set(e.clientX - box.left, false);
    const up = e => { grip.removeEventListener('pointermove', move); grip.removeEventListener('pointerup', up); set(e.clientX - box.left, true); };
    grip.addEventListener('pointermove', move); grip.addEventListener('pointerup', up);
  };
  const onKeyDown = ev => {
    if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
    const box = list();
    if (!box) return;
    ev.preventDefault(); ev.stopPropagation();
    set(box.width + (ev.key === 'ArrowRight' ? LISTW_STEP : -LISTW_STEP), true);
  };
  return <button type="button" className={styles.listgrip} data-testid="desk-listgrip" aria-label="Resize the list (drag, or arrow keys; double-click resets)"
    title="Drag to widen or narrow the list" onPointerDown={onPointerDown} onKeyDown={onKeyDown} onDoubleClick={() => set(null, true)} />;
}

export function Chip({text, tone, title, testid, ...rest}) {
  return <span className="ui-chip" data-tone={tone || 'mute'} title={title || undefined} data-testid={testid} {...rest}>{text}</span>;
}

// T-1829 (T-1474 Desk slice): a row's level on the one urgency scale (lib/urgency.js) is its unacknowledged alert tier
// (desk-rows.js: critical = a stop reached = act; action / decide = watch; acked or none = info)
const rowUrgency = row => urgencyOf(row.tier);

// T-2085 live check 29 Oct: the one legend of the row tones (a My trades card's dot, edge and figure), drawn once over the
// list so green / orange / red are never guessed. The words match the tone rule in desk-model.js rowView (positionTone).
export const TONE_LEGEND = Object.freeze([['ok', 'in profit or T1'], ['act', 'near the stop'], ['crit', 'at or through the stop'], ['', 'no live price']]);
export function ToneLegend() {
  return <p className={styles.legend} data-testid="desk-legend" aria-label="Colours on your trades">
    {TONE_LEGEND.map(([tone, text]) => <span key={text} className={styles.legendItem}><i className={styles.glyph} data-tone={tone || 'none'} aria-hidden="true" />{text}</span>)}
  </p>;
}

export function DeskRow({row, asset = null, selected, flash = false, glossary, onSelect}) {
  const v = M.rowView(row, glossary, selected);
  return (
    <button type="button" className={styles.row} role="option" data-key={row.key} data-urgency={rowUrgency(row)} data-tone={v.positionTone || undefined} data-pos={row.kind === 'position' ? row.positionId : undefined}
      aria-selected={selected} data-flash={flash ? 'true' : undefined} aria-label={asset ? `${asset} · ${v.ariaLabel}` : v.ariaLabel} data-dim={v.dim || undefined} data-test={v.test || undefined} data-pastsl={v.pastSl || undefined}
      data-capped={row.capped || undefined} data-testid="desk-row" onClick={() => onSelect(row.key)}>
      <span className={styles.glyph} data-tier={v.glyph} data-tone={v.positionTone || undefined} title={v.glyphTitle} />
      <span className={styles.rname} title={row.name} data-field="name">{row.name}</span>
      <span className={styles.rmetric} data-tone={v.metricTone || undefined} data-field="metric">{v.metric}</span>
      <span className={styles.rsub}>
        <span title={v.subTitle} data-field="line2">{v.line2}</span>
        {row.priceAge ? <span data-field="price-age" data-testid="desk-price-age">{row.priceAge}</span> : null}
        {v.dist ? <span className={styles.rdist} data-tone={v.distTone || undefined} data-testid="row-dist">{v.dist}</span> : null}
        {v.watch ? <span className={styles.rwait} data-testid="watch-only">{v.watch}</span> : null}
        {v.paper ? <span className={styles.rpaper} data-testid="paper-result">{v.paper}</span> : null}
        {v.take ? <span className={styles.rtake} data-testid="why-take">{[v.take.why, v.take.risk, v.take.since].filter(Boolean).join(' · ')}</span> : null}
        {v.backtest ? <span className={styles.rbt} data-tone={v.backtest.tone} data-testid="backtest-advisory">{v.backtest.text}</span> : null}
        {v.carry ? <span className={styles.rwait} data-testid="row-carry" title={v.carryTitle || undefined}>{v.carry}</span> : null}
      </span>
      <span className={styles.rlvl} title={v.line3Title} data-field="line3">{v.line3}</span>
      <span className={styles.rchips}>
        {v.dots.length ? <span className={styles.dots} data-testid="plain-dots" title={v.dotsTitle} aria-label={v.dotsLabel}>
          {v.dots.map(d => <i key={d.id} className={styles.dot} data-tone={d.tone} data-q={d.id} />)}</span> : null}
        {asset ? <Chip text={asset} tone="mute" testid="row-asset" /> : null}
        {v.side ? <span className={styles.side} data-field="side">{v.side}</span> : null}
        {v.dte ? <Chip text={v.dte.text} tone={v.dte.today ? 'act' : 'mute'} testid="row-expiry" /> : null}
        {v.evidence ? <Chip text={`Evidence · ${v.evidence.word}`} tone="info" title={v.evidence.title} testid="trade-evidence" /> : null}
        {v.status ? <Chip text={v.status.word} tone={v.status.tone} title={v.status.title} testid="idea-status" /> : null}
        {v.weak ? <Chip text={v.weak.short} tone="crit" title={v.weak.tip} testid="weak-entry" /> : null}
        {v.chips.map(c => <Chip key={c.text} text={c.text} tone={c.tone} data-field="chip" />)}
      </span>
    </button>
  );
}

/**
 * T-2114 (owner 28-29 Oct): every lane of both sections (Options, Stocks) and each section itself folds, remembered per
 * viewer (lib/ui-core/viewer-prefs.js, scope "desk"). Keys: "asset:<section>" and "<section>:<lane>". Until the viewer
 * chooses, Finished is folded (desk-rows.js FOLDED_BY_DEFAULT) and on a phone Watch only too (FOLDED_ON_PHONE).
 * Returns [{key: open}, set(key, open)]; DeskApp owns it so the keys g then 1-4 open a folded lane (T-1607).
 */
export const DESK_FOLD_SCOPE = 'desk';
const DESK_FOLD_KEYS = M.assetSections(M.LANES).flatMap(sec => [`asset:${sec.id}`, ...sec.lanes.map(l => `${sec.id}:${l.id}`)]);
export function useDeskFolds(phone) {
  const folded = phone ? M.FOLDED_ON_PHONE : M.FOLDED_BY_DEFAULT;
  return useFoldMap(DESK_FOLD_SCOPE, DESK_FOLD_KEYS, key => key.startsWith('asset:') || !folded.includes(key.split(':')[1]));
}
/** The fold keys that hide a lane: the lane in every section, and the sections (the keyboard's g then 1-4 opens them). */
export const laneFoldKeys = laneId => DESK_FOLD_KEYS.filter(k => k.endsWith(`:${laneId}`) || k.startsWith('asset:'));

/** {"asset:laneId": rows below the list's visible edge} for the idea sections (desk-view.js BELOW_LANES) of the Options
 * and Stocks sections, kept current on scroll and resize: the line under a section says how many wait below, so a card
 * out of view is never taken for a lost one. */
function useBelowCounts(ref, sig) {
  const [counts, setCounts] = useState({});
  useEffect(() => {
    const host = ref.current;
    if (!host) return undefined;
    let scroller = host;
    while (scroller && scroller !== document.body && !/(auto|scroll)/.test(getComputedStyle(scroller).overflowY)) scroller = scroller.parentElement;
    if (!scroller || scroller === document.body) scroller = null;
    let raf = 0;
    const measure = () => {
      raf = 0;
      const bottom = scroller ? scroller.getBoundingClientRect().bottom : window.innerHeight;
      const next = {};
      host.querySelectorAll('section[data-lane]').forEach(sec => {
        const id = sec.getAttribute('data-lane');
        if (!V.BELOW_LANES.includes(id)) return;
        next[`${sec.closest('[data-asset]')?.getAttribute('data-asset')}:${id}`] = [...sec.querySelectorAll('[data-testid="desk-row"]')].filter(n => n.getBoundingClientRect().top >= bottom).length;
      });
      setCounts(c => (JSON.stringify(c) === JSON.stringify(next) ? c : next));
    };
    const schedule = () => { if (!raf) raf = requestAnimationFrame(measure); };
    measure();
    const target = scroller || window;
    target.addEventListener('scroll', schedule, {passive: true});
    window.addEventListener('resize', schedule);
    return () => { cancelAnimationFrame(raf); target.removeEventListener('scroll', schedule); window.removeEventListener('resize', schedule); };
  }, [ref, sig]);
  return counts;
}

const CHART_DRAWERS = `${QUICK_VIEW_DRAWER_ID} ${DESK_CHART_DRAWER}`;

export default function DeskList({desk, selected, flash = null, glossary, onSelect, bp, phone, isAcked, folds, setFold, laneFoot = null, since = null}) {
  // T-1607 (desk-ctx-close, T-1280): a click on a row closes an open KPI drawer (the NIFTY context, a KPI's basis), as the
  // old Desk's panel did; the chart drawer stays (it follows the selection; data-drawer-keep exempts it from T-1942's
  // click-outside close)
  const drawer = useDrawer();
  const host = useRef(null);
  const pick = key => { if (String(drawer.openId || '').startsWith('kpi:')) drawer.close(); onSelect(key); };
  const [entryAll, setEntryAll] = useState(false);
  const phase = layoutPhase(useShellSession());
  const below = useBelowCounts(host, desk.lanes.map(l => `${l.id}:${l.rows.length}`).join('|') + `|${JSON.stringify(folds)}|${entryAll}`);
  // T-2009 (owner 26 Oct): two top-level sections, Options then Stocks (equity) (desk-rows.js assetSections), each with the
  // same lanes in the same order (urgency order set once from the whole list, lib/urgency.js) and its own counts. Lane-wide
  // lines (the Finished summary, older rows, the cap line) are drawn once, in the first section.
  const lanes = orderedSections('desk', phase, desk.lanes.filter(l => !l.hideLane), l => (l.rows || []).some(r => rowUrgency(r) === 'act'));
  const drawLane = (sec, first) => lane => {
    const fkey = `${sec.id}:${lane.id}`;
    const folded = folds[fkey] === false;
    let rows = lane.rows;
    const ev = lane.id === 'watch' ? M.watchLaneView(rows, {bp, phone, all: entryAll}) : null;
    if (ev) rows = rows.slice(0, ev.shown);
    const foldedAlerts = folded ? lane.rows.filter(r => (r.alerts || []).some(g => !isAcked(g) && (g.tier === 'critical' || g.tier === 'action'))).length : 0;
    const title = folded ? M.FOOTER_SHORT[lane.id] || lane.title : lane.title;
    const count = `${lane.total}${lane.historyCapped ? ' · newest 200 shown' : ''}${foldedAlerts ? ` · ${foldedAlerts} alert${foldedAlerts === 1 ? '' : 's'}` : ''}`;
    const nBelow = below[`${sec.id}:${lane.id}`];
    const fresh = lane.id === 'active' ? '' : V.newSinceText(lane.rows, since);   // T-2507: new since your last look
    return (
      // T-1645 (axe aria-required-children): one listbox per lane holding only its row options; heads and notes sit outside it
      <section key={lane.id} className={styles.lane} data-lane={lane.id} data-urgency={topUrgency(lane.rows.map(rowUrgency))} data-folded={folded || undefined} aria-label={`${sec.title} · ${lane.title}`}>
        {/* T-2114: every lane folds; folded it still shows its count and the newest row's time */}
        <FoldHead open={!folded} onToggle={() => setFold(fkey, folded)} className={styles.lanehead}
          newest={folded ? newestTime(lane.rows.map(r => r.sortAt)) : null} testid="desk-lane-head">
          <span title={lane.title}>{title}</span> <span className={styles.count} data-field="count">{count}</span>
          {fresh ? <span className={styles.count} data-testid="lane-new-since">{` · ${fresh}`}</span> : null}
        </FoldHead>
        {lane.note ? <p className={styles.lanesum} data-testid="lane-note">{lane.note}</p> : null}
        {folded ? null : <>
          {first && lane.summary ? <p className={styles.lanesum}>{lane.summary}</p> : null}
          {ev && !ev.hidden ? <button type="button" className="ui-btn" aria-expanded={ev.expanded} data-testid="watch-more" onClick={() => setEntryAll(a => !a)}>{ev.head}</button> : null}
          {!lane.rows.length ? <p className={styles.laneempty} data-tone={lane.id === 'active' && desk.trackerDown ? 'bad' : undefined}>{lane.empty}</p> : null}
          {rows.length ? <div className={styles.lanerows} role="listbox" aria-label={`${sec.title} · ${lane.title}`}>
            {rows.map(r => <DeskRow key={r.key} row={r} asset={sec.label} selected={selected === r.key} flash={flash === r.key} glossary={glossary} onSelect={pick} />)}</div> : null}
          {first && lane.more ? <p className={styles.lanebelow}>+{lane.more} more (older)</p> : null}
          {nBelow ? <p className={styles.lanebelow} data-testid="list-below">{V.belowText(rows.length - nBelow, rows.length, nBelow)}</p> : null}
          {first && laneFoot ? laneFoot(lanes.find(l => l.id === lane.id)) : null}
        </>}
      </section>
    );
  };
  return (
    <div ref={host} className={styles.lists} data-testid="desk-list" data-phase={phase} data-drawer-keep={CHART_DRAWERS}>
      <ToneLegend />
      {M.assetSections(lanes).map((sec, i) => {
        const open = folds[`asset:${sec.id}`] !== false;
        return (
          <section key={sec.id} className={styles.asset} data-asset={sec.id} data-testid="desk-asset-section" data-folded={open ? undefined : true} aria-label={sec.title}>
            <h2 className={styles.assethead}>
              <FoldHead open={open} onToggle={() => setFold(`asset:${sec.id}`, !open)} testid="desk-asset-head"
                newest={open ? null : newestTime(sec.lanes.flatMap(l => l.rows.map(r => r.sortAt)))}>
                <span>{sec.title}</span> <span className={styles.count} data-field="asset-count">{sec.total}</span>
              </FoldHead>
            </h2>
            {open ? sec.lanes.map(drawLane(sec, i === 0)) : null}
          </section>
        );
      })}
    </div>
  );
}
