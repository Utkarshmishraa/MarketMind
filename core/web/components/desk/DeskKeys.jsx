'use client';
// T-1607: the React Desk's keys, help sheet and first-run tour, as the old Desk (desk-v2.js keydown, buildPop,
// desk-tour.js). The key map, the help lines, the ack / snooze targets and the section numbering are desk-view.js
// (deskKeyOf, KEY_HELP, ackTargetOf, snoozeTargetOf, ackAllTargets, laneOfKey), the tour's steps and its offer rule are
// desk-tour.js (STEPS, decide), shared with the old Desk; only the React wiring lives here. No key approves or rejects;
// keys are ignored while typing in a field, with a modifier held, and while a drawer is open (Esc closes it there).
import {useEffect, useRef, useState} from 'react';
import {useDrawer} from '@/components/ui/Drawer';
import {M, V, F, TOUR} from './desk-core';
import styles from './Desk.module.css';
import {glossaryFor} from '@/lib/glossary';   // T-2551: the one glossary (the Desk's entries included)

const CASE = '[data-testid="desk-case"]';
const rowEl = key => document.querySelector(`[data-testid="react-desk"] [data-testid="desk-row"][data-key="${CSS.escape(String(key))}"]`);

/** T-2578: bring the case file's `n`th card (1-based, in the order shown: the viewer's own card order included) into view
 *  and flash it. True when the case has that many cards. */
const CASE_CARDS = '[data-testid="react-desk"] article.ui-card[data-card]';   // the case's grid
/** T-2852: the open case file's card titles in the order shown: the cards keys 1-9 flash, named in the help sheet. */
export function caseCardTitles() {
  if (typeof document === 'undefined') return [];
  return [...document.querySelectorAll(CASE_CARDS)].map(a => a.querySelector('.ui-card-title')?.textContent || '');
}
function flashCard(n) {
  const card = document.querySelectorAll(CASE_CARDS)[n - 1];
  if (!card) return false;
  document.querySelectorAll('[data-testid="react-desk"] [data-flash="true"]').forEach(node => node.removeAttribute('data-flash'));
  card.scrollIntoView({block: 'nearest'}); card.setAttribute('data-flash', 'true');
  return true;
}
function clearFlash() {
  const on = [...document.querySelectorAll('[data-testid="react-desk"] [data-flash="true"]')];
  on.forEach(n => n.removeAttribute('data-flash'));
  return on.length > 0;
}

/** ctx: {desk, row, selected, isAcked, actions, readOnly, select(key), unfold(laneId), openHelp()}. */
export function useDeskKeys(ctx) {
  const drawer = useDrawer();
  const ref = useRef(ctx);
  ref.current = {...ctx, drawerOpen: Boolean(drawer.openId)};
  useEffect(() => {
    let gPending = false, gTimer = null;
    const onKey = ev => {
      const c = ref.current;
      if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey || V.typingIn(ev.target)) return;
      const k = ev.key;
      if (k === 'Escape') { if (!c.drawerOpen && clearFlash()) ev.preventDefault(); return; }
      if (c.drawerOpen) return;   // the drawer owns the keys while it is open (Esc closes it)
      const act = V.deskKeyOf(k, gPending);
      if (act && act.id === 'lane') {
        gPending = false;
        const lane = V.laneOfKey(c.desk, act.n);
        if (lane) c.unfold(lane.id);   // T-2114: opens the lane wherever the viewer folded it
        const first = lane?.rows[0];
        if (first) { c.select(first.key); requestAnimationFrame(() => rowEl(first.key)?.scrollIntoView({block: 'nearest'})); }
        ev.preventDefault(); return;
      }
      gPending = false;
      if (!act) return;
      const caseNode = document.querySelector(CASE);
      if (act.id === 'card') { if (caseNode && flashCard(act.n)) ev.preventDefault(); return; }
      const row = c.row;
      const inList = !caseNode || !caseNode.contains(document.activeElement);
      if (act.id === 'move') {
        if (!inList) return;
        const next = M.neighbour(c.desk, c.selected, act.dir, M.laneOrder());
        if (next) { c.select(next); requestAnimationFrame(() => rowEl(next)?.scrollIntoView({block: 'nearest'})); }
        ev.preventDefault();
      } else if (act.id === 'enter') {
        // T-2009: Enter on a list control that is not a row (a section's fold button) does what the control does
        if (!inList || !caseNode || ev.target?.closest?.('button:not([data-testid="desk-row"]), a[href], summary')) return;
        const b = caseNode.querySelector('[data-testid="case-decision"] button:not([disabled])') || caseNode.querySelector('button:not([disabled]), a.ui-btn');
        if (b) { b.focus(); ev.preventDefault(); }
      } else if (act.id === 'ack' && row) {
        const g = V.ackTargetOf(row, c.isAcked); if (g && !c.readOnly) c.actions.ack(g, row); ev.preventDefault();
      } else if (act.id === 'ackAll') {
        if (!c.readOnly) V.ackAllTargets(c.desk, c.isAcked).forEach(t => c.actions.ack(t.g, t.row)); ev.preventDefault();   // never CRITICAL
      } else if (act.id === 'snooze' && row) {
        const g = V.snoozeTargetOf(row, c.isAcked); if (g && !c.readOnly) c.actions.snooze(g, act.minutes, row); ev.preventDefault();
      } else if (act.id === 'copy' && row?.symbol) {
        F.copyPlainText(F.kiteSymbolText(row.symbol) || String(row.symbol), () => {}); ev.preventDefault();
      } else if (act.id === 'g') {
        gPending = true; clearTimeout(gTimer); gTimer = setTimeout(() => { gPending = false; }, 1500);
      } else if (act.id === 'help') { c.openHelp(); ev.preventDefault(); }
      // 'chart' (f / F): DeskChartKeys (the shell's quick view, or the drawer chart)
    };
    // capture: on this page the Desk's ? and its keys come before the shell's page-wide ones (the old Desk had them in its frame)
    window.addEventListener('keydown', onKey, true);
    return () => { window.removeEventListener('keydown', onKey, true); clearTimeout(gTimer); };
  }, []);
}

/** The help sheet (the old Desk's ? popover): keys, sound, the tour, the glossary and Review. */
export function DeskHelp({onTour, onReview, learn = false, onLearn = null, cardTitles = []}) {
  const drawer = useDrawer();
  const [on, setOn] = useState(Boolean(learn));   // the sheet is drawn once; it shows its own switch's state
  return (
    <div className={styles.help} data-testid="desk-help">
      {onLearn ? <><h3>Learn mode</h3>
        {/* T-1645: the old Desk's Learn mode (one explanation line per case step), the app's one Learn preference */}
        <button type="button" className="ui-btn" data-testid="desk-learn" aria-pressed={on} title="Adds one plain-words explanation line to each case card"
          onClick={() => { setOn(v => !v); onLearn(); }}>{on ? 'Learn mode: ON (switch off)' : 'Learn mode: OFF (switch on)'}</button></> : null}
      <h3>Keys (no key approves or rejects)</h3>
      <dl className={styles.keys}>{V.keyHelpLines(cardTitles).map(([k, v]) => <div key={k}><dt><kbd>{k}</kbd></dt><dd>{v}</dd></div>)}</dl>
      <h3>Sound, alerts/day</h3>
      <p className={styles.state}>Sound: one on / off button in the app&apos;s header (loudness = your system volume). Alerts/day: Settings.</p>
      <h3>Tour</h3>
      <button type="button" className="ui-btn" data-testid="desk-tour-start" title="Replays the first-run tour. Skip ends it at any step; it never blocks a click."
        onClick={() => { drawer.close(); onTour(); }}>Take the tour ({TOUR.STEPS.length} steps, non-modal)</button>
      <h3>Glossary</h3>
      <dl className={styles.gloss} data-testid="desk-glossary">{glossaryFor('desk').map(g => <div key={g.id}>
        <dt>{g.term}</dt><dd>{g.text}</dd></div>)}</dl>
      <h3>Layout</h3>
      <button type="button" className="ui-btn" title="Today, Why no alert, and Alert history; Watching has its own Desk button"
        onClick={() => { drawer.close(); onReview(); }}>Review</button>
    </div>
  );
}

// the element each tour part points at on this page
const PART = {kpis: '[data-testid="react-desk"] .ui-kpis', list: '[data-testid="desk-list"]', case: `${CASE}, [data-testid="desk-case-empty"]`,
  review: '[data-testid="desk-review-open"]', help: '[data-testid="desk-help-open"]'};
const readSeen = () => { try { return window.localStorage.getItem(TOUR.STORE); } catch { return null; } };
const markSeen = () => { try { window.localStorage.setItem(TOUR.STORE, TOUR.VERSION); } catch { /* preference only */ } };

/** {step, offer, start(), end(), go(i)}: offered once per tour version, never started by itself during the session. */
export function useDeskTour(phaseId) {
  const [step, setStep] = useState(-1);
  const [offer, setOffer] = useState('none');
  const decided = useRef(false);
  useEffect(() => {
    if (decided.current || !phaseId || phaseId === 'unknown') return;
    decided.current = true;
    const what = TOUR.decide({seenVersion: readSeen(), phaseId});
    if (what === 'start') { markSeen(); setStep(0); } else setOffer(what);
  }, [phaseId]);
  const start = () => { markSeen(); setOffer('none'); setStep(0); };
  const end = () => setStep(-1);
  const go = i => (i >= TOUR.STEPS.length ? setStep(-1) : setStep(Math.max(0, i)));
  return {step, offer, start, end, go};
}

/** The tour card: beside nothing it blocks (no overlay, no focus trap); Back / Next / Skip; Esc ends it. */
export function DeskTour({tour}) {
  const s = tour.step >= 0 ? TOUR.STEPS[tour.step] : null;
  useEffect(() => {
    if (!s) return undefined;
    const t = document.querySelector(PART[s.part] || '');
    if (t) { t.setAttribute('data-tour-target', 'true'); t.scrollIntoView?.({block: 'nearest'}); }
    return () => { if (t) t.removeAttribute('data-tour-target'); };
  }, [s]);
  if (!s) return null;
  const last = tour.step === TOUR.STEPS.length - 1;
  return (
    <div className={styles.tour} role="dialog" aria-modal="false" aria-label="Desk tour" data-testid="desk-tour" data-part={s.part}
      onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); tour.end(); } }}>
      <strong>{`Tour ${tour.step + 1} of ${TOUR.STEPS.length} · ${s.title}`}</strong>
      <p>{s.text}</p>
      <div className={styles.touracts}>
        <button type="button" className="ui-btn" disabled={tour.step === 0} onClick={() => tour.go(tour.step - 1)}>Back</button>
        <button type="button" className="ui-btn" onClick={() => tour.go(tour.step + 1)}>{last ? 'Done' : 'Next'}</button>
        <button type="button" className="ui-btn" onClick={tour.end}>Skip</button>
      </div>
    </div>
  );
}

/** "Tour" in the tools while the session runs (the old Desk's strip chip). */
export function TourChip({tour}) {
  if (tour.offer !== 'chip' || tour.step >= 0) return null;
  return <button type="button" className="ui-btn" data-testid="desk-tour-chip" onClick={tour.start}
    title="Tour after the close: a six-step tour of the new desk. It never starts by itself during the session; press to take it now, or find it later in the ? menu.">Tour</button>;
}
