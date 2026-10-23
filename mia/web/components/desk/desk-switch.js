// T-1574 (owner 24 Oct 2026): which Desk /orchestrator shows while the React Desk is tried. The framed Desk stays the
// default; ?desk=new (or the saved choice) shows the React Desk, ?desk=old the framed one. The saved choice is a
// per-browser preference on the app's one preference helper (components/ui/learn-preference.js). Pure; unit-tested.
import {createLearnPreference} from '@/components/ui/learn-preference';

export const DESK_CHOICE_KEY = 'mm.desk.layout';
const pref = createLearnPreference(DESK_CHOICE_KEY, {enabledValue: 'new', disabledValue: 'old'});

/** 'new' | 'old' from the URL query (?desk=) first, then the saved choice (true = the new Desk); 'old' by default. */
export function deskChoice(search, savedNew) {
  let q = null;
  try { q = new URLSearchParams(String(search || '')).get('desk'); } catch { q = null; }
  if (q === 'new' || q === 'old') return q;
  return savedNew ? 'new' : 'old';
}
export const savedNewDesk = storage => pref.readLearn(storage);
export const saveNewDesk = (on, storage) => pref.writeLearn(on, storage);
