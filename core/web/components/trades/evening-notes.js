// T-2507 C (design 3, 8.1): the evening notes' words, moved from System > Checks to Trades (owner 8 Nov 2026: a card of the one Trades page) and evening
// notes (the one home; the Dashboard's evening recap links here). Pure: the server POST /session/notes body, a saved
// note in words, and the screenshot payload. The server stores notes and screenshots on this machine only.
import {istClock} from '@/lib/ist-format';

export const NOTE_CATEGORIES = Object.freeze(['observation', 'rule / mistake', 'price', 'alert', 'ai', 'system', 'other']);
const RULE_PREFIX = '[rule / mistake] ';
export const EVENING_NOTES_ANCHOR = 'evening-notes';
export const EVENING_NOTES_HREF = `/personal-trades?tab=history#${EVENING_NOTES_ANCHOR}`;   // owner 10 Nov 2026: the journal is on History
/** True when the page was opened at the evening notes (EVENING_NOTES_HREF's hash): Trades opens History's journal view there. */
export const atEveningNotes = (hash) => hash === `#${EVENING_NOTES_ANCHOR}`;

/** Body for the server POST /session/notes: its categories are fixed, so "rule / mistake" is saved as "other" with a prefix. */
export function noteBody(category, symbol, text) {
  const sym = String(symbol || '').trim().toUpperCase().slice(0, 40);
  const body = `${category === 'rule / mistake' ? RULE_PREFIX : ''}${sym ? `${sym} · ` : ''}${String(text || '').trim()}`;
  return {category: category === 'rule / mistake' ? 'other' : category, text: body};
}

/** A saved note in words: {time, category, text}. */
export function noteView(n) {
  const text = String(n?.text || '');
  const rule = text.startsWith(RULE_PREFIX);
  return {time: istClock(n?.recorded_at) || '', category: rule ? 'rule / mistake' : n?.category || '', text: rule ? text.slice(RULE_PREFIX.length) : text};
}

/** The server day's notes (GET /session/notes, oldest first) newest first, at most `max`. */
export function notesOf(body, max = 20) {
  return (Array.isArray(body?.items) ? body.items : []).map(noteView).reverse().slice(0, max);
}

/** The POST /session/screenshots body for an image read as a data URL (received time = now; source LIQUIDE). */
export function screenshotPayload({dataUrl, filename, symbol, note, now}) {
  return {image_base64: dataUrl, filename: String(filename || 'screenshot').slice(0, 120), received_at: new Date(now).toISOString(),
    source: 'LIQUIDE', symbol: String(symbol || '').trim(), note: String(note || '').trim()};
}

/** The line after a screenshot save. */
export const screenshotSaved = r => (r?.duplicate ? 'Already saved earlier (same image)' : `Screenshot saved${r?.sha256_prefix ? ` (${r.sha256_prefix})` : ''}`);

/** One note save (the form's rule, T-2307: tested without a browser). Nothing happens while the box is empty or a save
 *  is pending; the words stay in the box until the save answers (cleared on success, kept with the reason on a failure).
 *  `ui` = {setSaving, setText, setMessage}; `save()` resolves once the server stored the note. -> true when saved. */
export async function saveNoteFlow({text, saving}, save, ui) {
  if (!String(text || '').trim() || saving) return false;
  ui.setSaving(true);
  try { await save(); ui.setText(''); ui.setMessage('Note saved'); return true; }
  catch (err) { ui.setMessage(err?.message || 'Note not saved'); return false; }
  finally { ui.setSaving(false); }
}
