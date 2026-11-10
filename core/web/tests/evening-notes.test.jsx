// T-2507 C: the evening notes moved from System > Checks to Trades > History > Journal and evening notes (anchor
// #evening-notes). The note body and words, the screenshot payload, and the card the Journal renders.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderWithQuery as render} from './support/render-query';
import {EveningNotesView} from '../components/trades/EveningNotes.jsx';
import {EVENING_NOTES_HREF, NOTE_CATEGORIES, noteBody, notesOf, saveNoteFlow, screenshotPayload, screenshotSaved} from '../components/trades/evening-notes.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = f => readFileSync(path.join(here, f), 'utf8');

describe('evening notes model', () => {
  it('saves "rule / mistake" as the server category other, with its prefix and the symbol', () => {
    expect(noteBody('rule / mistake', ' nifty ', ' chased the entry ')).toEqual({category: 'other', text: '[rule / mistake] NIFTY · chased the entry'});
    expect(noteBody('observation', '', 'opening range held')).toEqual({category: 'observation', text: 'opening range held'});
    expect(NOTE_CATEGORIES).toContain('rule / mistake');
  });
  it("lists the server day's notes newest first, the prefix read back as the category", () => {
    const body = {items: [{recorded_at: '2026-10-23T09:20:00+05:30', category: 'observation', text: 'gap held'},
      {recorded_at: '2026-10-23T15:40:00+05:30', category: 'other', text: '[rule / mistake] NIFTY · no stop'}]};
    expect(notesOf(body)).toEqual([{time: '15:40', category: 'rule / mistake', text: 'NIFTY · no stop'}, {time: '09:20', category: 'observation', text: 'gap held'}]);
    expect(notesOf(null)).toEqual([]);
  });
  it('builds the screenshot body (received now, source LIQUIDE) and says a duplicate', () => {
    const p = screenshotPayload({dataUrl: 'data:image/png;base64,AAA', filename: 'x.png', symbol: ' RELIANCE ', note: ' fill ', now: Date.parse('2026-10-23T10:00:00Z')});
    expect(p).toEqual({image_base64: 'data:image/png;base64,AAA', filename: 'x.png', received_at: '2026-10-23T10:00:00.000Z', source: 'LIQUIDE', symbol: 'RELIANCE', note: 'fill'});
    expect(screenshotSaved({duplicate: true})).toBe('Already saved earlier (same image)');
    expect(screenshotSaved({sha256_prefix: 'ab12cd34'})).toBe('Screenshot saved (ab12cd34)');
  });
});

describe('Evening notes card (Trades > History > Journal and evening notes)', () => {
  it('renders the form, the day count, the screenshot fold and the anchor', () => {
    const html = render(<EveningNotesView notes={[{time: '15:40', category: 'observation', text: 'gap held'}]} screenshots={2} onSaveNote={() => {}} onSaveShot={() => {}} />);
    expect(html).toContain('id="evening-notes"');
    expect(html).toContain('aria-label="Evening notes"');
    expect(html).toMatch(/Evening notes.*1 today/);
    expect(html).toContain('aria-label="What did you see?"');
    expect(html).toContain('Save note');
    expect(html).toContain('Add a screenshot · 2 today');
    expect(html).toContain('gap held');
  });
  it('says notes are not available, never an empty day', () => {
    const html = render(<EveningNotesView notesError="server unreachable" onSaveNote={() => {}} onSaveShot={() => {}} />);
    expect(html).toContain("Could not read today&#x27;s notes");   // T-2560: plain words; the raw reason under Details
    expect(html).toMatch(/<details[^>]*data-part="detail"><summary>Details<\/summary><p[^>]*>server unreachable<\/p>/);
    expect(html).not.toMatch(/0 today/);
  });
  it('is a card of Trades; the Dashboard link opens it (owner 8 Nov 2026: the one Trades page)', () => {
    expect(EVENING_NOTES_HREF).toBe('/personal-trades?tab=history#evening-notes');
    const page = read('../components/trades/TradesPage.jsx');
    // owner 10 Nov 2026: the notes are the first card of History's Journal and evening notes view, which the link opens
    expect(page).toMatch(/journalCards\(\{schedule, notes: <EveningNotes \/>/);
    expect(page).toMatch(/hash === `#\$\{EVENING_NOTES_ANCHOR\}`\) setHistoryView\('journal'\)/);
    expect(page).toMatch(/getElementById\(EVENING_NOTES_ANCHOR\)/);
  });
});

// T-2307 (moved from the Playwright spec evening-notes-submit.spec.ts): a note stays in the box while its save is pending,
// the button says "Saving…" and is disabled, and once saved the box empties and the day's notes are read again (the saved
// note then shows in the list, as the card above renders it).
describe('Evening notes save (the form rule, saveNoteFlow)', () => {
  const ui = () => {
    const log = [];
    return {log, setSaving: v => log.push(['saving', v]), setText: v => log.push(['text', v]), setMessage: v => log.push(['message', v])};
  };
  it('pending: saving on, the words kept; answered: the box empties, "Note saved", saving off', async () => {
    let release;
    const held = new Promise(r => { release = r; });
    const u = ui();
    const done = saveNoteFlow({text: 'opening range held', saving: false}, () => held, u);
    await Promise.resolve();
    expect(u.log).toEqual([['saving', true]]);   // the box still holds the words, the button is "Saving…"
    release();
    expect(await done).toBe(true);
    expect(u.log).toEqual([['saving', true], ['text', ''], ['message', 'Note saved'], ['saving', false]]);
  });
  it('a failed save keeps the words and says why; an empty box or a pending save sends nothing', async () => {
    const u = ui();
    expect(await saveNoteFlow({text: 'x', saving: false}, () => Promise.reject(new Error('server unreachable')), u)).toBe(false);
    expect(u.log).toEqual([['saving', true], ['message', 'server unreachable'], ['saving', false]]);
    let sent = 0;
    expect(await saveNoteFlow({text: '  ', saving: false}, () => { sent += 1; }, ui())).toBe(false);
    expect(await saveNoteFlow({text: 'again', saving: true}, () => { sent += 1; }, ui())).toBe(false);
    expect(sent).toBe(0);
  });
  it('the button follows the saving state; a saved note re-reads the day\'s notes', () => {
    const view = read('../components/trades/EveningNotes.jsx');
    expect(view).toMatch(/<button type="submit" className=\{styles\.pill\} disabled=\{saving\}>\{saving \? 'Saving…' : 'Save note'\}<\/button>/);
    expect(view).toMatch(/saveNoteFlow\(\{text, saving\}, \(\) => onSaveNote\(category, symbol, text\), \{setSaving, setText, setMessage\}\)/);
    expect(render(<EveningNotesView notes={[]} onSaveNote={() => {}} onSaveShot={() => {}} />)).toMatch(/<button type="submit"[^>]*>Save note<\/button>/);
    const hook = read('../hooks/useEveningNotes.ts');
    expect(hook).toMatch(/addSessionNote\(text, category\),\s*onSuccess: \(\) => client\.invalidateQueries\(\{queryKey: EVENING_KEYS\.notes\}\)/);
  });
});
