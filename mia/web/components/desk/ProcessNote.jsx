'use client';
// T-1657: the case file's "Your process note" card. It reads the idea's saved notes and the allowed vocabulary (the
// fixed failure reasons and the text limits) from GET /ideas/{idea_id}/process, never a copy, and saves a note with
// POST /ideas/{idea_id}/process through the Desk's one URL rule (desk-core deskApi: the app's orchestrator proxy, whose
// writes go to the service-write proxy). The server checks the note; its refusal is shown in its own words. A phone or
// a remote screen only reads. Recording only: no decision reads a process note and nothing is ordered.
import {useCallback, useEffect, useState} from 'react';
import {plainLabel, plainText} from '@/lib/ui-core/plain-words.js';
import {deskApi, F} from './desk-core';
import styles from './Desk.module.css';

export const PROCESS_TITLE = 'Your process note';
const SHOWN = 5;   // the newest notes in the card; older ones are counted, never scrolled
const EMPTY = {followed: '', rule: '', code: '', note: '', mood: ''};
const reasonText = code => plainLabel(code);
const planText = v => (v === true ? 'Followed the plan' : v === false ? 'Did not follow the plan' : null);

function noteLine(n) {
  return [planText(n.followed_plan), n.rule_broken ? `rule broken: ${n.rule_broken}` : null,
    n.failure_code ? `what went wrong: ${reasonText(n.failure_code)}` : null, n.note, n.mood ? `mood: ${n.mood}` : null].filter(Boolean).join('; ');
}

/** `ideaId` of the selected row; `readOnly`: list only; `save(ideaId, body)` posts (useDeskActions saveProcess). */
export default function ProcessNote({ideaId, readOnly, save}) {
  const [read, setRead] = useState({state: 'loading'});
  const [form, setForm] = useState(EMPTY);
  const [status, setStatus] = useState({text: '', tone: ''});
  const load = useCallback(async () => {
    try {
      const r = await fetch(deskApi(`/ideas/${encodeURIComponent(ideaId)}/process?mode=live`));
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
      setRead({state: 'ok', ...d});
    } catch (e) { setRead({state: 'error', reason: e.message}); }
  }, [ideaId]);
  useEffect(() => { setForm(EMPTY); setStatus({text: '', tone: ''}); setRead({state: 'loading'}); load(); }, [load]);

  if (read.state === 'loading') return <p className={styles.state} data-testid="process-note">Reading your notes…</p>;
  if (read.state === 'error') return <p className={styles.state} data-testid="process-note" role="status">Your notes could not be read: {plainText(read.reason)}</p>;
  const notes = Array.isArray(read.notes) ? read.notes : [];
  const limits = read.limits || {};
  const set = key => e => setForm(f => ({...f, [key]: e.target.value}));
  const filled = Object.values(form).some(v => String(v).trim());
  const submit = async e => {
    e.preventDefault();
    if (readOnly || !filled) return;
    const body = {followed_plan: form.followed === '' ? null : form.followed === 'yes'};
    for (const [key, field] of [['rule', 'rule_broken'], ['code', 'failure_code'], ['note', 'note'], ['mood', 'mood']]) {
      if (form[key].trim()) body[field] = form[key].trim();
    }
    setStatus({text: 'Saving…', tone: ''});
    try {
      await save(ideaId, body);
      setForm(EMPTY);
      setStatus({text: '✓ Saved. Recorded only, nothing is ordered.', tone: 'ok'});
      load();
    } catch (err) { setStatus({text: `Not saved: ${plainText(err.message)}`, tone: 'act'}); }
  };
  const newest = notes.slice(-SHOWN).reverse();
  return (
    <div className={styles.facts} data-testid="process-note">
      {newest.length ? <ol className={styles.events} aria-label="Your saved notes" data-testid="process-notes">
        {newest.map((n, i) => <li key={`${n.recorded_at}-${i}`} data-testid="process-saved"><span className={styles.tm}>{F.hhmm(n.recorded_at)}</span><span /><span>{noteLine(n) || 'empty note'}</span></li>)}
      </ol> : <p className={styles.state}>No note on this idea yet.</p>}
      {notes.length > SHOWN ? <p className={styles.label}>{notes.length - SHOWN} earlier note{notes.length - SHOWN === 1 ? '' : 's'} not shown</p> : null}
      {readOnly ? <p className={styles.state}>Read-only screen: write your note on the desk PC.</p> : (
        <form className={styles.processForm} onSubmit={submit} aria-label="Write a process note">
          <label>Did you follow the plan?
            <select value={form.followed} onChange={set('followed')}>
              <option value="">Not saying</option><option value="yes">Yes</option><option value="no">No</option>
            </select>
          </label>
          <label>Which rule did you break?
            <input type="text" value={form.rule} maxLength={limits.rule_broken} onChange={set('rule')} placeholder="needed when you did not follow the plan" />
          </label>
          <label>What went wrong?
            <select value={form.code} onChange={set('code')}>
              <option value="">Nothing / not sure</option>
              {(read.failure_codes || []).map(c => <option key={c} value={c}>{reasonText(c)}</option>)}
            </select>
          </label>
          <label>Note
            <textarea rows={2} value={form.note} maxLength={limits.note} onChange={set('note')} />
          </label>
          <label>Mood
            <input type="text" value={form.mood} maxLength={limits.mood} onChange={set('mood')} placeholder="optional, one word" />
          </label>
          <span className={styles.acts}>
            <button type="submit" className="ui-btn" disabled={!filled}>Save note</button>
            <span className={styles.state} role="status" data-testid="process-status" data-tone={status.tone || undefined}>{status.text}</span>
          </span>
        </form>
      )}
      <p className={styles.label}>For your own review only: no decision reads it.</p>
    </div>
  );
}
