'use client';
// T-1607, restored 9 Nov 2026 (owner: "refactor, not change"): the Desk's keys, help sheet and first-run tour, as the
// old Desk (components/desk/DeskKeys.jsx before the 8 Nov rebuild). The key map and the help lines are ./case-model.js
// (the old desk-view.js deskKeyOf / KEY_HELP), the tour's steps and its offer rule lib/desk-logic/desk-tour.js. No key
// approves or rejects anything; keys are ignored while typing in a field, with a modifier held, and while a drawer is
// open (Esc closes it there).
import {useEffect, useRef, useState} from 'react';
import {useDrawer} from '@/components/ui/Drawer';
import {glossaryFor} from '@/lib/glossary';
import TOUR from '@/lib/desk-logic/desk-tour.js';
import {deskKeyOf, keyHelpLines, neighbour, typingIn} from './case-model';
import styles from './Case.module.css';

const CASE = '[data-testid="desk-case"]';
const CARDS = '[data-testid="idea-case"] article.ui-card';
const rowEl = key => document.querySelector(`[data-testid="desk-row"][data-key="${CSS.escape(String(key))}"]`);
const rowButton = key => rowEl(key)?.querySelector('button');

/** The open case's card titles in the order shown (the cards keys 1-9 flash, named in the help sheet). */
export function caseCardTitles() {
  if (typeof document === 'undefined') return [];
  return [...document.querySelectorAll(CARDS)].map(a => a.querySelector('.ui-card-title')?.textContent || '');
}
function flashCard(n) {
  const card = document.querySelectorAll(CARDS)[n - 1];
  if (!card) return false;
  document.querySelectorAll('[data-flash="true"]').forEach(node => node.removeAttribute('data-flash'));
  card.scrollIntoView({block: 'nearest'});
  card.setAttribute('data-flash', 'true');
  return true;
}
function clearFlash() {
  const on = [...document.querySelectorAll('[data-flash="true"]')];
  on.forEach(n => n.removeAttribute('data-flash'));
  return on.length > 0;
}

/** ctx: {sections, rows, selected, select(key), openHelp(), openChart(), copy()}. */
export function useDeskKeys(ctx) {
  const drawer = useDrawer();
  const ref = useRef(ctx);
  ref.current = {...ctx, drawerOpen: Boolean(drawer.openId)};
  useEffect(() => {
    let gPending = false, gTimer = null;
    const go = key => { ref.current.select(key); requestAnimationFrame(() => rowEl(key)?.scrollIntoView({block: 'nearest'})); };
    const onKey = ev => {
      const c = ref.current;
      if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey || typingIn(ev.target)) return;
      if (ev.key === 'Escape') { if (!c.drawerOpen && clearFlash()) ev.preventDefault(); return; }
      if (c.drawerOpen) return;
      const act = deskKeyOf(ev.key, gPending);
      if (act?.id === 'lane') {
        gPending = false;
        const first = c.sections[act.n - 1]?.rows[0];
        if (first) go(first.key);
        ev.preventDefault();
        return;
      }
      gPending = false;
      if (!act) return;
      const caseNode = document.querySelector(CASE);
      const inList = !caseNode || !caseNode.contains(document.activeElement);
      if (act.id === 'card') { if (flashCard(act.n)) ev.preventDefault(); }
      else if (act.id === 'move') { if (inList) { const next = neighbour(c.rows, c.selected, act.dir); if (next) go(next); ev.preventDefault(); } }
      else if (act.id === 'enter') {
        if (!inList || !caseNode || ev.target?.closest?.('button:not([data-testid="desk-row"] button), a[href], summary')) return;
        const b = document.querySelector('[data-testid="idea-case"] button:not([disabled]), [data-testid="idea-case"] a.ui-btn') || caseNode.querySelector('a.ui-btn');
        if (b) { b.focus(); ev.preventDefault(); }
      } else if (act.id === 'copy') { if (c.copy()) ev.preventDefault(); }
      else if (act.id === 'chart') { if (c.openChart()) ev.preventDefault(); }
      else if (act.id === 'g') { gPending = true; clearTimeout(gTimer); gTimer = setTimeout(() => { gPending = false; }, 1500); }
      else if (act.id === 'help') { c.openHelp(); ev.preventDefault(); }
    };
    window.addEventListener('keydown', onKey, true);
    return () => { window.removeEventListener('keydown', onKey, true); clearTimeout(gTimer); };
  }, []);
  // a moved selection keeps the keyboard on its row
  useEffect(() => { if (ctx.selected && document.activeElement?.closest?.('[data-testid="desk-row"]')) rowButton(ctx.selected)?.focus(); }, [ctx.selected]);
}

export const SOUND_HELP = 'Sound: the on / off button in the app’s header; each alert type’s tone, voice and volume are on System › Health, card Chrome notifications. Alerts/day: Settings.';

/** The help sheet (the old Desk's ? popover): keys, sound, the tour and the glossary. */
export function DeskHelp({onTour, cardTitles = []}) {
  const drawer = useDrawer();
  const terms = glossaryFor('desk');
  return <div className={styles.help} data-testid="desk-help">
    <h3>Keys (no key approves or rejects)</h3>
    <dl className={styles.keys}>{keyHelpLines(cardTitles).map(([k, v]) => <div key={k}><dt><kbd>{k}</kbd></dt><dd>{v}</dd></div>)}</dl>
    <h3>Sound, alerts/day</h3>
    {/* T-3937: per-family tones, volume and voice live on System › Health, Chrome notifications (components/alerts-global/SoundSettings) */}
    <p className={styles.state} data-testid="desk-help-sound">{SOUND_HELP}</p>
    <h3>Tour</h3>
    <button type="button" className="ui-btn" data-testid="desk-tour-start" onClick={() => { drawer.close(); onTour(); }}>
      {`Take the tour (${TOUR.STEPS.length} steps)`}</button>
    {/* owner 8-9 Nov: each figure is explained behind its own ?, so the Desk lists no terms; no empty heading either */}
    {terms.length ? <><h3>Glossary</h3>
      <dl className={styles.gloss} data-testid="desk-glossary">{terms.map(g => <div key={g.id}><dt>{g.term}</dt><dd>{g.text}</dd></div>)}</dl></> : null}
  </div>;
}

const PART = {kpis: '[data-testid="desk-top"]', list: '[data-testid="desk-list"]', case: `${CASE}, [data-testid="desk-case-empty"]`,
  help: '[data-testid="desk-help-open"]'};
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
  return {step, offer, start: () => { markSeen(); setOffer('none'); setStep(0); }, end: () => setStep(-1),
    go: i => setStep(i >= TOUR.STEPS.length ? -1 : Math.max(0, i))};
}

/** The tour card: it blocks nothing (no overlay, no focus trap); Back / Next / Skip; Esc ends it. */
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
  return <div className={styles.tour} role="dialog" aria-modal="false" aria-label="Ideas tour" data-testid="desk-tour" data-part={s.part}
    onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); tour.end(); } }}>
    <strong>{`Tour ${tour.step + 1} of ${TOUR.STEPS.length} · ${s.title}`}</strong>
    <p>{s.text}</p>
    <div className={styles.touracts}>
      <button type="button" className="ui-btn" disabled={tour.step === 0} onClick={() => tour.go(tour.step - 1)}>Back</button>
      <button type="button" className="ui-btn" onClick={() => tour.go(tour.step + 1)}>{last ? 'Done' : 'Next'}</button>
      <button type="button" className="ui-btn" onClick={tour.end}>Skip</button>
    </div>
  </div>;
}

/** "Tour" beside the ? while the session runs (the old Desk's strip chip). */
export function TourChip({tour}) {
  if (tour.offer !== 'chip' || tour.step >= 0) return null;
  return <button type="button" className="ui-btn" data-testid="desk-tour-chip" onClick={tour.start}
    title="A short tour of Ideas. It never starts by itself during the session.">Tour</button>;
}
