'use client';
// T-1601 (part B): the React Desk on a phone, as the old Desk (desk-v2.js T-1348 phone tabs, the case file over the list,
// ‹ Back, read-only): two tabs (your trades; every idea section) over ONE list, no row chosen by itself; a tap opens the
// case full width in place of the list, ‹ Back (or Esc) returns to the list on the same tab. The phone is read-only
// (desk-core deskReadOnly: no acknowledge, snooze, track or reject there) and never sounds (the shell's rule). The tabs and
// their counts are desk-view.js PHONE_TABS / phoneTabOf / phoneTabCounts, shared with the old Desk.
import {useEffect, useState} from 'react';
import {V} from './desk-core';
import styles from './DeskTools.module.css';

/** {tab, setTab, list(desk)}: the phone's tab and the Desk model with only that tab's lanes. */
export function usePhoneTab() {
  const [tab, setTab] = useState('active');
  const list = desk => ({...desk, lanes: desk.lanes.filter(l => V.phoneTabOf(l.id) === tab)});
  return {tab, setTab, list};
}

export function PhoneTabs({desk, tab, onTab}) {
  return (
    <div className={styles.tabs} role="group" aria-label="Trades or ideas" data-testid="desk-phone-tabs">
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
