// T-4140 (from T-3996, live 17 Nov 2026): the shared choice chips (components/ui/ChoiceChips: the Ideas kinds and sides,
// Home's index, the alert history kinds, the news window, the research rule filter) marked the chosen chip only with
// aria-pressed, and no stylesheet gave a pressed shared button a face, so the chosen chip looked like every other on
// every page; the Option chain alone had styled its own pickers. Root cause: lib/ui-core/ui.css had no pressed rule.
// Now the shared button has ONE pressed look and the Option chain pickers use it (their own copies are deleted).
// What this cannot prove: static markup has no paint, so the look itself is checked live; here: the chosen chip (and
// only it) carries the state the rule reads, and the rule gives it a face, an edge and a text colour of its own.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import ChoiceChips from '../components/ui/ChoiceChips';

const WEB = path.join(__dirname, '..');
const css = rel => readFileSync(path.join(WEB, rel), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
/** The declarations of every rule that lists `sel` among its selectors. */
const rulesOf = (src, sel) => [...src.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(m => m[1].trim().split(/\s*,\s*/).includes(sel)).map(m => m[2]);
const CHOICES = [{id: 'all', label: 'All'}, {id: 'options', label: 'Options', count: 3}, {id: 'stocks', label: 'Stocks', note: 'not yet'}];

describe('T-4140 the chosen chip of a choice row is marked on every page', () => {
  it('the chosen chip, and only it, is a pressed shared button', () => {
    const html = renderToStaticMarkup(<ChoiceChips label="Kind of idea" choices={CHOICES} value="options" onChoose={() => {}} />);
    const chips = [...html.matchAll(/<button[^>]*>/g)].map(m => m[0]);
    expect(chips).toHaveLength(3);
    for (const chip of chips) expect(chip).toMatch(/class="ui-btn"/);
    expect(chips.filter(c => /aria-pressed="true"/.test(c))).toHaveLength(1);
    expect(chips[1]).toMatch(/aria-pressed="true"/);
    expect(chips[0]).toMatch(/aria-pressed="false"/);
  });

  it('one shared rule gives a pressed shared button its own face, edge and text colour; no bold (a choice never changes width)', () => {
    const ui = css('lib/ui-core/ui.css');
    const pressed = rulesOf(ui, ".ui-btn[aria-pressed='true']");
    expect(pressed).toHaveLength(1);                                     // old code: no pressed rule at all
    expect(rulesOf(ui, ".ui-btn[data-pressed='yes']")).toEqual(pressed);   // the same rule marks a picker link
    const plain = rulesOf(ui, '.ui-btn')[0];
    for (const prop of ['background', 'border-color', 'color']) {
      const own = pressed[0].match(new RegExp(`(?:^|[;\\s])${prop}:\\s*([^;]+)`));
      expect(own, prop).not.toBeNull();
      expect(plain, prop).not.toContain(own[1].trim());                  // not the plain button's value
    }
    expect(pressed[0]).not.toMatch(/font-weight/);
    // it comes after the hover rule of equal weight, so hovering the chosen chip keeps its look
    expect(ui.indexOf(".ui-btn[aria-pressed='true']")).toBeGreaterThan(ui.indexOf('.ui-btn:hover'));
  });

  it('the Option chain pickers keep no pressed look of their own (they had the only one)', () => {
    for (const own of ['components/market-insight/InsightScreen.module.css', 'components/market-insight/ResearchPage.module.css']) {
      expect(css(own), own).not.toMatch(/data-pressed/);
    }
  });
});
