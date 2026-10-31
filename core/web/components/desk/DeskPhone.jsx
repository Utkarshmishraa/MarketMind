'use client';
// T-1601 (part B): the React Desk on a phone, as the old Desk (desk-v2.js T-1348 phone tabs, the case file over the list,
// ‹ Back, read-only): one tab per Desk lane (T-2507 B2: Ready, Not takeable now, Done today; your open trades are on
// Trades) over ONE list, no row chosen by itself; a tap opens the
// case full width in place of the list, ‹ Back (or Esc) returns to the list on the same tab. The phone is read-only
// (desk-core deskReadOnly: no acknowledge, snooze, track or reject there) and never sounds (the shell's rule). The tabs and
// their counts are desk-view.js PHONE_TABS / phoneTabOf / phoneTabCounts, shared with the old Desk.
import {useEffect, useMemo, useState} from 'react';
import {V} from './desk-core';
import styles from './DeskTools.module.css';

/** {tab, setTab, list(desk)}: the phone's tab and the Desk model with only that tab's lanes. */
export function usePhoneTab() {
  const [tab, setTab] = useState(V.PHONE_TABS[0][0]);
  const list = desk => ({...desk, lanes: desk.lanes.filter(l => V.phoneTabOf(l.id) === tab)});
  return {tab, setTab, list};
}

export function PhoneTabs({desk, tab, onTab}) {
  return (
    <div className={styles.tabs} role="group" aria-label="Desk lanes" data-testid="desk-phone-tabs">
      {V.phoneTabCounts(desk.lanes).map(t => <button key={t.id} type="button" data-tab={t.id} aria-pressed={tab === t.id} onClick={() => onTab(t.id)}>{t.text}</button>)}
    </div>
  );
}

/** Esc on the phone's open case goes back to the list (a drawer's own Esc closes the drawer first). */
export function usePhoneBack(on, back) {
  useEffect(() => {
    if (!on) return undefined;
    const onKey = ev => { if (ev.key === 'Escape' && !ev.defaultPrevented && !document.querySelector('.ui-drawer[data-open="true"]')) back(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [on, back]);
}

// T-937 / T-1607: the sources the phone boot hold waits for: every source the Desk reads at load (useDeskReads; the
// session-outcomes read waits for the closed phase) and the ones its tools draw from (acks, the alert cap, /desk/watch)
const BOOT_SOURCES = Object.freeze(['monitor', 'picks', 'observed', 'plan', 'budget', 'ideas', 'config', 'history', 'alertHistory', 'dayPolicy',
  'niftyCtx', 'familyEvidence', 'watch', 'acks', 'riskDay', 'alertCap']);

/** 'off' (wider than a phone) | 'hold' | 'ready' | 'timeout' (desk-view.js bootPhase); once shown it never holds again. */
export function useBootHold(phone, reads, capAnswered) {
  const [state, setState] = useState(() => (phone ? 'hold' : 'off'));
  const [timedOut, setTimedOut] = useState(false);
  useEffect(() => { const t = setTimeout(() => setTimedOut(true), V.BOOT_HOLD_MAX_MS); return () => clearTimeout(t); }, []);
  const answered = useMemo(() => {
    const a = new Set(Object.keys(reads.at).concat(Object.keys(reads.err)));
    if (capAnswered) a.add('alertCap');
    return a;
  }, [reads.at, reads.err, capAnswered]);
  const next = state === 'hold' ? V.bootPhase({phone, waiting: BOOT_SOURCES, answered, timedOut}) : state;
  useEffect(() => {
    if (state !== 'hold' || next === 'hold') return undefined;
    // shown on the next frame, after the answers of this render are painted (the old Desk's bootCheck)
    const r = requestAnimationFrame(() => setState(next));
    return () => cancelAnimationFrame(r);
  }, [state, next]);
  return state;
}

/** The phone's loading mask while the boot hold lasts (out of flow: nothing under it moves when it goes). */
export function BootMask({state}) {
  if (state !== 'hold') return null;
  return <div className={styles.bootmask} role="status" aria-label="Loading desk" data-testid="desk-bootmask">
    <p>Loading desk…</p>{[0, 1, 2, 3, 4, 5].map(i => <div key={i} className={styles.skeleton} />)}</div>;
}
