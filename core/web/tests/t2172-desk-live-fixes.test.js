// Live 29 Oct 07:18 (OnePlus Open, Desk on 32e4bf73): "This row's events" printed one letter per line, the Alert card's
// state chip read "ACKNOWL…" and its Event row "PLAN exit reached". Behaviour: the CSS rules that place and size these.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import F from '../lib/desk-logic/desk-format.js';

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');

describe('Desk live fixes 29 Oct', () => {
  it("the events list places its own time, dot and text (the shared dot's grid area does not apply there)", () => {
    expect(read('components/desk/Desk.module.css')).toMatch(/\.events li > \* \{ grid-area: auto; \}/);
  });
  it('a card state chip is never cut with an ellipsis; the head wraps instead', () => {
    const css = read('lib/ui-core/ui.css');
    const chip = css.match(/\.ui-card-right > \.ui-chip \{([^}]*)\}/)[1];
    expect(chip).not.toMatch(/ellipsis/);
    expect(css).toMatch(/\.ui-card-head:has\(> \.ui-card-right > \.ui-chip\) \{ flex-wrap: wrap; \}/);
  });
  it('a Desk state line keeps its height in the Desk column (never squeezed to an empty bar)', () => {
    expect(read('components/desk/Desk.module.css')).toMatch(/\.stateline \{ flex: none;/);
  });
  it('an event code reads as a sentence', () => {
    expect(F.eventWords('PLAN_EXIT_REACHED')).toBe('Plan exit reached');
    expect(F.eventWords('TARGET_1_HIT')).toBe('Target 1 hit');
    expect(F.eventWords('')).toBe('');
  });
});
