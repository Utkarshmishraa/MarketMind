'use client';
// T-1574: the Desk's list column in React, in two sections, Options then Stocks (equity) (T-2009), each with Ready -
// verified, the folded line Being tested on paper (owner 5 Nov 2026: read-only, one line per idea with its reason), then
// the footer section Done today (folded by default; T-2111 lanes). T-2507 B2: your open trades are
// on Trades; the list's one line about them links there. Rows, lanes, their order and every word come from the
// Desk's model (desk-model.js buildDesk lanes, rowView, entryLaneView); this file only draws them. Selecting a row never
// reorders the list.
import {useEffect, useRef, useState} from 'react';
import FoldHead from '@/components/ui/FoldHead';
import Popover from '@/components/ui/Popover';
import {SideHead, SideNav, sideActive} from '@/components/ui/SideNav';   // Part 9: the one left menu
import {useFoldMap} from '@/components/ui/use-viewer-prefs';
import {newestTime} from '@/lib/ui-core/viewer-prefs.js';
import {useDrawer} from '@/components/ui/Drawer';
import {QUICK_VIEW_DRAWER_ID} from '@/components/chart/quick-view-context';
import {DESK_CHART_DRAWER} from './DeskChart';
import {layoutPhase} from '@/lib/poll-cadence';
import {useShellSession} from '@/lib/shell-session';
import {orderedSections, topUrgency, urgencyOf} from '@/lib/urgency';
import {openRiskTotal} from '@/lib/open-risk';
import {needsYou, newSince} from '@/lib/alert-view';   // T-2592: the one alert view-model
import {M, V} from './desk-core';
import styles from './Desk.module.css';

export function Chip({text, tone, title, testid, ...rest}) {
  return <span className="ui-chip" data-tone={tone || 'mute'} title={title || undefined} data-testid={testid} {...rest}>{text}</span>;
}

// T-1829 (T-1474 Desk slice): a row's level on the one urgency scale (lib/urgency.js) is its unacknowledged alert tier
// (desk-rows.js: critical = a stop reached = act; action / decide = watch; acked or none = info)
const rowUrgency = row => urgencyOf(row.tier);

/** T-2507 B2 (lead, 31 Oct 2026): the Desk's one line about your open trades, "2 open trades ›", to Trades sorted by risk.
 *  The count is the header's own (lib/open-risk.js openRiskTotal on /risk-day); nothing when none are open or unknown. */
export function OpenTradesLink({riskDay}) {
  const t = openRiskTotal(riskDay);
  if (!(t.open > 0) || !t.href) return null;
  return <a className={styles.opentrades} href={t.href} data-testid="desk-open-trades">{`${t.open} open trade${t.open === 1 ? '' : 's'} ›`}</a>;
}

export function DeskRow({row, asset = null, selected, flash = false, glossary, onSelect}) {
  const v = M.rowView(row, glossary, selected);
  return (
    <button type="button" className={`ui-side-item ${styles.row}`} role="option" data-key={row.key} data-urgency={rowUrgency(row)}
      {...sideActive(selected, 'selected')} data-flash={flash ? 'true' : undefined} aria-label={asset ? `${asset} · ${v.ariaLabel}` : v.ariaLabel} data-dim={v.dim || undefined} data-test={v.test || undefined} data-pastsl={v.pastSl || undefined}
      data-capped={row.capped || undefined} data-testid="desk-row" onClick={() => onSelect(row.key)}>
      <span className={styles.glyph} data-tier={v.glyph} title={v.glyphTitle} />
      <span className={styles.rname} title={row.name} data-field="name">{row.name}</span>
      <span className={styles.rmetric} data-field="metric">{v.metric}</span>
      <span className={styles.rsub}>
        <span title={v.subTitle} data-field="line2">{v.line2}</span>
        {v.dist ? <span className={styles.rdist} data-tone={v.distTone || undefined} data-testid="row-dist">{v.dist}</span> : null}
        {v.alertNow ? <span className={styles.rpaper} data-testid="alert-vs-now">{v.alertNow}</span> : null}
        {v.watch ? <span className={styles.rwait} data-testid="watch-only">{v.watch}</span> : null}
        {v.levelsAge ? <span className={styles.rpaper} data-testid="levels-age">{v.levelsAge}</span> : null}
        {v.exposure ? <span className={styles.rpaper} data-testid="idea-exposure">{v.exposure}</span> : null}
        {v.ideaLines.map(line => <span key={line} className={styles.rpaper} data-testid="idea-line">{line}</span>)}
        {v.paper ? <span className={styles.rpaper} data-testid="paper-result">{v.paper}</span> : null}
        {v.take ? <span className={styles.rtake} data-testid="why-take">{[v.take.why, v.take.risk, v.take.since].filter(Boolean).join(' · ')}</span> : null}
        {v.backtest ? <span className={styles.rbt} data-tone={v.backtest.tone} data-testid="backtest-advisory">{v.backtest.text}</span> : null}
      </span>
      <span className={styles.rlvl} title={v.line3Title} data-field="line3">{v.line3}</span>
      <span className={styles.rchips}>
        {v.dots.length ? <span className={styles.dots} data-testid="plain-dots" title={v.dotsTitle} aria-label={v.dotsLabel}>
          {v.dots.map(d => <i key={d.id} className={styles.dot} data-tone={d.tone} data-q={d.id} />)}</span> : null}
        {asset ? <Chip text={asset} tone="mute" testid="row-asset" /> : null}
        {v.side ? <span className={styles.side} data-field="side">{v.side}</span> : null}
        {v.dte ? <Chip text={v.dte.text} tone={v.dte.today ? 'act' : 'mute'} testid="row-expiry" /> : null}
        {v.status ? <Chip text={v.status.word} tone={v.status.tone} title={v.status.title} testid="idea-status" /> : null}
        {v.weak ? <Chip text={v.weak.short} tone="crit" title={v.weak.tip} testid="weak-entry" /> : null}
        {v.myStrategy ? <Chip text="My strategy" tone="info" title={v.myStrategy} testid="my-strategy" /> : null}
        {v.chips.map(c => <Chip key={c.text} text={c.text} tone={c.tone} data-field="chip" />)}
      </span>
    </button>
  );
}

/** Owner 5 Nov 2026 ("everything else is tracked automatically on paper"): one read-only line per idea being tested on
 *  paper, its name and the one reason it is not verified (the server's watch_reason). No buttons on the line; selecting
 *  it opens its case (read-only facts). */
export function PaperRow({row, selected, onSelect}) {
  const reason = (row.desk && row.desk.reason) || row.chip?.text || 'not verified yet';
  return (
    <button type="button" className={`ui-side-item ${styles.row}`} role="option" data-key={row.key} {...sideActive(selected, 'selected')}
      data-dim="true" data-paper="true" data-testid="desk-row" aria-label={`${row.name} · being tested on paper: ${reason}`} onClick={() => onSelect(row.key)}>
      <span className={styles.rname} title={row.name} data-field="name">{row.name}</span>
      <span className={styles.rsub}>
        {row.myStrategy ? (row.ideaLines || []).map(line => <span key={line} className={styles.rpaper} data-testid="my-strategy-line">{line}</span>) : null}
        <span className={styles.rwait} data-testid="paper-reason">{reason}</span>
      </span>
    </button>
  );
}

/** "Being tested on paper: 3 ideas ›" (the folded paper line's head). */
/** T-3035: a lane's line under its head. The proof rule is a few words in every asset section with the full sentence one
 *  hover or press away; the book's direction count (one figure for the whole book) is drawn once, in the first section. */
export function LaneNote({lane, first}) {
  if (!lane.proofShort && !lane.book) return lane.note ? <p className={styles.lanesum} data-testid="lane-note">{lane.note}</p> : null;
  const book = first && lane.book ? lane.book : '';
  if (!book && !lane.proofShort) return null;
  return (
    <p className={styles.lanesum} data-testid="lane-note">
      {book}{book && lane.proofShort ? ' · ' : ''}
      {lane.proofShort ? <>{lane.proofShort} · <Popover trigger="proof rule ›" label="What proof an idea type needs" title={lane.proofRule} width={420}
        triggerClassName={styles.proofbtn} panelClassName={styles.proofrule} triggerProps={{'data-testid': 'lane-proof-rule'}}>{lane.proofRule}</Popover></> : null}
    </p>
  );
}

export const paperHead = n => `Being tested on paper: ${n} idea${n === 1 ? '' : 's'} ›`;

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

export default function DeskList({desk, selected, flash = null, glossary, onSelect, bp, phone, isAcked, folds, setFold, laneFoot = null, since = null, riskDay = null, controls = null}) {
  // T-1607 (desk-ctx-close, T-1280): a click on a row closes an open KPI drawer (the NIFTY context, a KPI's basis), as the
  // old Desk's panel did; the chart drawer stays (it follows the selection; data-drawer-keep exempts it from T-1942's
  // click-outside close)
  const drawer = useDrawer();
  const host = useRef(null);
  const pick = key => { if (String(drawer.openId || '').startsWith('kpi:')) drawer.close(); onSelect(key); };
  const [entryAll, setEntryAll] = useState(false);
  const phase = layoutPhase(useShellSession());
  const below = useBelowCounts(host, desk.lanes.map(l => `${l.id}:${l.rows.length}`).join('|') + `|${JSON.stringify(folds)}|${entryAll}`);
  // T-2009 (owner 26 Oct) / T-2951: top-level sections Index options, Stock options, Stocks (equity) (desk-rows.js assetSections), each with the
  // same lanes in the same order (urgency order set once from the whole list, lib/urgency.js) and its own counts. Lane-wide
  // lines (the Finished summary, older rows, the cap line) are drawn once, in the first section.
  // T-3144: the My strategy filter: only those rows, in their lanes, with their own counts; nothing is hidden until asked
  const [mineOnly, setMineOnly] = useState(false);
  const mineCount = M.myStrategyCount(desk.lanes);
  const shown = mineOnly ? M.myStrategyLanes(desk.lanes) : desk.lanes;
  const lanes = orderedSections('desk', phase, shown.filter(l => !l.hideLane), l => (l.rows || []).some(r => rowUrgency(r) === 'act'));
  const drawLane = (sec, first) => lane => {
    const fkey = `${sec.id}:${lane.id}`;
    const folded = folds[fkey] === false;
    let rows = lane.rows;
    const ev = lane.id === 'watch' ? M.watchLaneView(rows, {bp, phone, all: entryAll}) : null;
    if (ev) rows = rows.slice(0, ev.shown);
    const foldedAlerts = folded ? lane.rows.filter(r => (r.alerts || []).some(g => needsYou(g, isAcked(g)))).length : 0;
    const paper = lane.id === 'watch';
    const title = paper ? paperHead(lane.total) : folded ? M.FOOTER_SHORT[lane.id] || lane.title : lane.title;
    const count = `${lane.total}${lane.historyCapped ? ' · newest 200 shown' : ''}${foldedAlerts ? ` · ${foldedAlerts} alert${foldedAlerts === 1 ? '' : 's'}` : ''}`;
    const nBelow = below[`${sec.id}:${lane.id}`];
    const fresh = newSince(lane.rows.map(r => r && r.sortAt), since).text;   // T-2507: new since your last look (lib/alert-view.js)
    return (
      // T-1645 (axe aria-required-children): one listbox per lane holding only its row options; heads and notes sit outside it
      <section key={lane.id} className={styles.lane} data-lane={lane.id} data-urgency={topUrgency(lane.rows.map(rowUrgency))} data-folded={folded || undefined} aria-label={`${sec.title} · ${lane.title}`}>
        {/* T-2114: every lane folds; folded it still shows its count and the newest row's time */}
        <SideHead open={!folded} onToggle={() => setFold(fkey, folded)} title={paper ? title : lane.title} foldedTitle={title} count={paper ? (foldedAlerts ? `${foldedAlerts} alert${foldedAlerts === 1 ? '' : 's'}` : null) : count} foldCount={null}
          newest={newestTime(lane.rows.map(r => r.sortAt))} testid="desk-lane-head"
          extra={fresh ? <span className="ui-side-count" data-testid="lane-new-since">{fresh}</span> : null} />
        <LaneNote lane={lane} first={first} />
        {folded ? null : <>
          {first && lane.summary ? <p className={styles.lanesum}>{lane.summary}</p> : null}
          {ev && !ev.hidden ? <button type="button" className="ui-btn" aria-expanded={ev.expanded} data-testid="watch-more" onClick={() => setEntryAll(a => !a)}>{ev.head}</button> : null}
          {!lane.rows.length ? <p className={styles.laneempty}>{lane.empty}</p> : null}
          {rows.length ? <div className={styles.lanerows} role="listbox" aria-label={`${sec.title} · ${lane.title}`}>
            {rows.map(r => (paper ? <PaperRow key={r.key} row={r} selected={selected === r.key} onSelect={pick} />
              : <DeskRow key={r.key} row={r} asset={sec.label} selected={selected === r.key} flash={flash === r.key} glossary={glossary} onSelect={pick} />))}</div> : null}
          {first && lane.more ? <p className={styles.lanebelow}>+{lane.more} more (older)</p> : null}
          {nBelow ? <p className={styles.lanebelow} data-testid="list-below">{V.belowText(rows.length - nBelow, rows.length, nBelow)}</p> : null}
          {first && laneFoot ? laneFoot(lanes.find(l => l.id === lane.id)) : null}
        </>}
      </section>
    );
  };
  return (
    // Part 9 (owner 4 Nov): the Desk's views (Review, Watching, TEST data) sit right-aligned above the first row
    <SideNav ref={host} label="Desk list" className={styles.lists} testid="desk-list" data-phase={phase} data-drawer-keep={CHART_DRAWERS}
      controls={controls} controlsLabel="Desk views">
      <OpenTradesLink riskDay={riskDay} />
      {M.myStrategySides(desk.mySignals) ? <p className={styles.lanesum} data-testid="my-strategy-sides">{M.myStrategySides(desk.mySignals)}</p> : null}
      {mineCount || mineOnly ? <button type="button" className="ui-btn" aria-pressed={mineOnly} data-testid="my-strategy-filter" onClick={() => setMineOnly(on => !on)}>
        {mineOnly ? 'Show all ideas' : `My strategy only (${mineCount})`}</button> : null}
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
    </SideNav>
  );
}
