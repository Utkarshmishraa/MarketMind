// T-2507 C: the evening notes moved from System > Checks to Trades > History > Journal and evening notes (anchor
// #evening-notes). The note body and words, the screenshot payload, and the card the Journal renders.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderWithQuery as render} from './support/render-query';
import {EveningNotesView} from '../components/personal/EveningNotes.jsx';
import {EVENING_NOTES_HREF, NOTE_CATEGORIES, noteBody, notesOf, screenshotPayload, screenshotSaved} from '../components/personal/evening-notes.js';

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
  it('is the Journal of History, with the import last and folded; the link opens it', () => {
    expect(EVENING_NOTES_HREF).toBe('/personal-trades?tab=history#evening-notes');
    const journal = read('../components/personal/JournalView.jsx');
    expect(journal.indexOf('<EveningNotes />')).toBeLessThan(journal.indexOf('<details'));
    expect(journal).toMatch(/<details[^>]*data-testid="tradebook-import"/);
    expect(read('../components/personal/PersonalTrades.jsx')).toMatch(/\['journal', 'Journal and evening notes'\]/);
  });
});
