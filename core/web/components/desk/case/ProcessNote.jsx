'use client';
// T-1657: the case file's "Your process note" card. It reads the idea's saved notes and the allowed vocabulary (the
// fixed failure reasons and the text limits) from GET /ideas/{idea_id}/process, never a copy, and saves a note with
// POST /ideas/{idea_id}/process through the Desk's one URL rule (desk-core deskApi: the app's orchestrator proxy, whose
// writes go to the service-write proxy). The server checks the note; its refusal is shown in its own words. A phone or
// a remote screen only reads. Recording only: no decision reads a process note and nothing is ordered.
import EmptyState from '@/components/ui/EmptyState';
import ReadError from '@/components/ui/ReadError';
import {lastGoodText} from '@/lib/read-failure';
import {useCallback, useEffect, useState} from 'react';
import {plainLabel, plainText} from '@/lib/ui-core/plain-words.js';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {istClock} from '@/lib/ist-format';
import {PROCESS_PATH} from './case-model';
import styles from './Case.module.css';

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
const CLOSE_KIND = Object.freeze({PLAN_STOP: 'Plan stop', PLAN_TARGET: 'Plan target', PLAN_TIME: 'Plan time', AFTER_PLAN_END: 'After the plan ended', EARLY_EXIT: 'Early exit', UNKNOWN: 'Close reason unknown'});

export default function ProcessNote({ideaId, readOnly, save, lessonOnly = false, closeKind = null}) {
  const [read, setRead] = useState({state: 'loading'});
  const [form, setForm] = useState(EMPTY);
  const [status, setStatus] = useState({text: '', tone: ''});
  const load = useCallback(async () => {
    try {
      const r = await fetch(`${orchestratorBaseUrl()}${PROCESS_PATH(ideaId)}`);
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
      setRead({state: 'ok', ...d, readAt: Date.now()});
    } catch (e) { setRead(r => ({state: 'error', reason: e.message, readAt: r.readAt || null})); }
  }, [ideaId]);
  useEffect(() => { setForm(EMPTY); setStatus({text: '', tone: ''}); setRead({state: 'loading'}); load(); }, [load]);

  if (read.state === 'loading') return <p className={styles.state} data-testid="process-note">Reading your notes…</p>;
  // T-2558: the shared failed-read face: what is missing, the last good read, Retry for this read only (no raw reason)
  if (read.state === 'error') return <div data-testid="process-note"><ReadError what="your notes on this idea" lastGood={lastGoodText(read.readAt)} onRetry={load} /></div>;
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
      setStatus({text: lessonOnly ? '✓ Lesson saved. Recorded only, nothing is ordered.' : '✓ Saved. Recorded only, nothing is ordered.', tone: 'ok'});
      load();
    } catch (err) { setStatus({text: `Not saved: ${plainText(err.message)}`, tone: 'act'}); }
  };
  const newest = notes.slice(-SHOWN).reverse();
  const lessonRecorded = notes.some(n => typeof n.followed_plan === 'boolean');
  const lesson = async followed => {
    if (readOnly || lessonRecorded) return;
    if (followed === false) { setForm(f => ({...f, followed: 'no'})); return; }
    setStatus({text: 'Saving…', tone: ''});
    try {
      await save(ideaId, {followed_plan: true});
      setStatus({text: '✓ Lesson saved. Recorded only, nothing is ordered.', tone: 'ok'});
      load();
    } catch (err) { setStatus({text: `Not saved: ${plainText(err.message)}`, tone: 'act'}); }
  };
  return (
    <div className={styles.facts} data-testid="process-note">
      {lessonOnly ? <>
        <p className={styles.state} data-testid="close-kind">Trade result: {CLOSE_KIND[closeKind] || 'Close reason not available'}</p>
        {!readOnly && !lessonRecorded ? <div className={styles.processLesson}>
          <p className={styles.label}>One lesson for this trade</p>
          <div className={styles.acts}>
            <button type="button" className="ui-btn" onClick={() => lesson(true)}>I followed the plan</button>
            <button type="button" className="ui-btn" onClick={() => lesson(false)}>I did not follow it</button>
          </div>
          {form.followed === 'no' ? <form className={styles.processForm} onSubmit={submit} aria-label="Record a lesson">
            <label>Which rule did you break?
              <input autoFocus required type="text" value={form.rule} maxLength={limits.rule_broken} onChange={set('rule')} />
            </label>
            <button type="submit" className="ui-btn" disabled={!form.rule.trim()}>Save lesson</button>
          </form> : null}
          <span className={styles.state} role="status" data-testid="process-status" data-tone={status.tone || undefined}>{status.text}</span>
        </div> : null}
        {readOnly ? <p className={styles.state}>Read-only screen: record your lesson on the desk PC.</p> : null}
        {lessonRecorded ? <p className={styles.state} data-testid="lesson-recorded">Lesson recorded once.</p> : null}
      </> : null}
      {newest.length ? <ol className={styles.events} aria-label="Your saved notes" data-testid="process-notes">
        {newest.map((n, i) => <li key={`${n.recorded_at}-${i}`} data-testid="process-saved"><span className={styles.tm}>{istClock(n.recorded_at)}</span><span /><span>{noteLine(n) || 'empty note'}</span></li>)}
      </ol> : <EmptyState title="No note on this idea yet." reason="Saved notes appear here after you record one." />}
      {notes.length > SHOWN ? <p className={styles.label}>{notes.length - SHOWN} earlier note{notes.length - SHOWN === 1 ? '' : 's'} not shown</p> : null}
      {lessonOnly ? null : readOnly ? <p className={styles.state}>Read-only screen: write your note on the desk PC.</p> : (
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
