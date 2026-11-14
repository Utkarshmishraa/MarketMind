// @vitest-environment node
// T-2626 (owner: plain labels inside cards, no hidden words): at an 851 px window the Dashboard cut "Biggest moves ·
// NIFTY 50" to 114 of 161 px with an ellipsis. Root cause: the one card head (lib/ui-core/ui.css, used by every
// CardGrid card) gave .ui-card-title `overflow: hidden; text-overflow: ellipsis` inside a `white-space: nowrap` head,
// so any title longer than its room was cut. Every card title now wraps instead.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

const css = readFileSync(fileURLToPath(new URL('../lib/ui-core/ui.css', import.meta.url)), 'utf8')
  .replace(/\/\*[\s\S]*?\*\//g, '');

/** Every declaration block whose selector list names .ui-card-title as the styled element (not a pseudo-element). */
function titleBlocks() {
  return [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)]
    .filter(([, sel]) => sel.split(',').some(s => /\.ui-card-title(\[[^\]]*\]|:not\([^)]*\))*\s*$/.test(s.trim())))
    .map(([, sel, body]) => ({sel: sel.trim(), body}));
}
/** T-2172 (live 29 Oct, Desk on a OnePlus Open: the Alert card's state chip read "ACKNOWL…"): every rule styling a
 *  card head's state chip. T-3380: folded in from the old exact-rule test; the wrap itself is checked live. */
const chipBlocks = () => [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)]
  .filter(([, sel]) => sel.split(',').some(s => /\.ui-card-right\s*>\s*\.ui-chip\s*$/.test(s.trim())))
  .map(([, sel, body]) => ({sel: sel.trim(), body}));

describe('card titles wrap, never cut', () => {
  it('finds the shared title rules', () => {
    expect(titleBlocks().length).toBeGreaterThan(2);
  });
  it('no title rule truncates to one line with an ellipsis or hides the overflow', () => {
    for (const {sel, body} of titleBlocks()) {
      expect(body, sel).not.toMatch(/text-overflow:\s*ellipsis/);
      expect(body, sel).not.toMatch(/overflow(-x)?:\s*hidden/);
      expect(body, sel).not.toMatch(/white-space:\s*nowrap/);
      expect(body, sel).not.toMatch(/-webkit-line-clamp/);
    }
  });
  it('a card state chip is never cut with an ellipsis either (T-2172)', () => {
    expect(chipBlocks().length).toBeGreaterThan(0);
    for (const {sel, body} of chipBlocks()) expect(body, sel).not.toMatch(/text-overflow:\s*ellipsis/);
  });
  it('the title itself turns wrapping back on inside the one-row head', () => {
    const base = titleBlocks().find(b => b.sel === '.ui-card-title');
    expect(base.body).toMatch(/white-space:\s*normal/);
    expect(base.body).toMatch(/overflow-wrap:\s*break-word/);
    expect(base.body).toMatch(/min-width:\s*0/);
  });
  it('a title beside only the fold button or an age may shrink (and so wrap) instead of overflowing the card', () => {
    const inHead = titleBlocks().find(b => b.sel === '.ui-card-head > .ui-card-title');
    expect(inHead.body).toMatch(/flex:\s*0 1 auto/);
  });
});
