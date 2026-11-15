'use client';
// T-2507 C (design 3 "Evening review notes", 8.1): the one place to write the day's notes and keep screenshots for the
// evening review, on Trades (anchor #evening-notes; the Dashboard's evening recap
// links here). Moved from System > Checks. Notes and screenshots are stored by the server on this machine only.
import {useRef, useState} from 'react';
import {useEveningNotes} from '@/hooks/useEveningNotes';
import {EVENING_NOTES_ANCHOR, NOTE_CATEGORIES, noteBody, notesOf, saveNoteFlow, screenshotPayload, screenshotSaved} from './evening-notes';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import styles from './Trades.module.css';
import IndexDatalist, {INDEX_DATALIST_ID} from './IndexDatalist';

const readImage = file => new Promise((resolve, reject) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result));
  r.onerror = () => reject(new Error('Could not read the file'));
  r.readAsDataURL(file);
});

/** Pure view (tests render it with simulated answers). `onSaveNote(category, symbol, text)` and `onSaveShot(file, fields)`
 *  resolve to the line to show (or throw with the server's reason). */
/** The note's save button: disabled and "Saving…" while its save is pending (saveNoteFlow sets `saving`). */
export const SaveNoteButton = ({saving}) => <button type="submit" className={styles.pill} disabled={saving}>{saving ? 'Saving…' : 'Save note'}</button>;

export function EveningNotesView({notes = [], notesError = '', notesAt = null, onRetryNotes, screenshots = null, onSaveNote, onSaveShot}) {
  const [category, setCategory] = useState('observation');
  const [symbol, setSymbol] = useState('');
  const [text, setText] = useState('');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [shot, setShot] = useState({symbol: '', note: ''});
  const file = useRef(null);
  const saveNote = e => {
    e.preventDefault();
    return saveNoteFlow({text, saving}, () => onSaveNote(category, symbol, text), {setSaving, setText, setMessage});
  };
  const saveShot = async e => {
    e.preventDefault();
    const f = file.current?.files?.[0];
    if (!f) return;
    try { setMessage(await onSaveShot(f, shot)); if (file.current) file.current.value = ''; }
    catch (err) { setMessage(err?.message || 'Screenshot not saved'); }
  };
  return <section id={EVENING_NOTES_ANCHOR} className={styles.panel} aria-label="Evening notes" data-testid="evening-notes">
    <h2>Evening notes <span className={styles.dim}>{notesError ? 'not available' : `${notes.length} today`}</span></h2>
    {notesError ? <ErrorState what="today's notes" message="You can still write one; it is saved when the server answers." lastGood={notesAt}
      onRetry={onRetryNotes} detail={notesError} /> : null}
    <form className={styles.noteForm} onSubmit={saveNote}>
      <select aria-label="Category" value={category} onChange={e => setCategory(e.target.value)}>{NOTE_CATEGORIES.map(c => <option key={c}>{c}</option>)}</select>
      <input aria-label="Symbol (optional)" placeholder="symbol" maxLength={40} value={symbol} onChange={e => setSymbol(e.target.value)} list={INDEX_DATALIST_ID} />
      <IndexDatalist />
      <input aria-label="What did you see?" placeholder="What did you see?" maxLength={1900} value={text} onChange={e => setText(e.target.value)} className={styles.grow} />
      <SaveNoteButton saving={saving} />
    </form>
    {message ? <p className={styles.dim} role="status" data-testid="evening-notes-message">{message}</p> : null}
    <ul className={styles.noteList} data-testid="evening-notes-list">{notes.map((n, i) => <li key={i}><span className={styles.num}>{n.time || '—'}</span> · {n.category} · {n.text}</li>)}</ul>
    {!notes.length && !notesError ? <EmptyState title="No evening notes today" reason="Write what you saw in the market above; each saved note shows here with its time." /> : null}
    <details className={styles.noteShots}>
      <summary>Add a screenshot · {screenshots ?? '–'} today</summary>
      <form className={styles.noteForm} onSubmit={saveShot}>
        <input ref={file} type="file" accept="image/png,image/jpeg" aria-label="Image (PNG/JPEG)" required />
        <input aria-label="Screenshot symbol" placeholder="symbol" value={shot.symbol} onChange={e => setShot(v => ({...v, symbol: e.target.value}))} />
        <input aria-label="Screenshot note" placeholder="note" value={shot.note} onChange={e => setShot(v => ({...v, note: e.target.value}))} className={styles.grow} />
        <button type="submit" className={styles.pill}>Save screenshot</button>
      </form>
      <p className={styles.dim}>Kept on this machine only, as reference evidence, not a verified trade. Crop out your name, phone number and account details first.</p>
    </details>
    <p className={styles.dim}>Do not paste passwords, tokens or account numbers.</p>
  </section>;
}

export default function EveningNotes() {
  const {notes, screenshots, saveNote, saveScreenshot} = useEveningNotes();
  const count = Array.isArray(screenshots.data?.items) ? screenshots.data.items.length : null;
  return <EveningNotesView notes={notesOf(notes.data)} notesError={notes.error && !notes.data ? notes.error : ''} notesAt={notes.at} onRetryNotes={notes.reload} screenshots={count}
    onSaveNote={async (category, symbol, text) => { const b = noteBody(category, symbol, text); await saveNote(b.text, b.category); }}
    onSaveShot={async (f, fields) => screenshotSaved(await saveScreenshot(screenshotPayload({dataUrl: await readImage(f), filename: f.name,
      symbol: fields.symbol, note: fields.note, now: Date.now()})))} />;
}
