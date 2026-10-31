import fs from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {caseRevealDelta} from '../lib/case-reveal.js';

// T-2419 (owner 30 Oct 16:35, reproduced live: a card picked at list scroll 5,000 px jumped the Desk to 384 px)
const ui = fs.readFileSync(path.resolve(__dirname, '../lib/ui-core/ui.css'), 'utf8');
describe('T-2419 selecting a card never moves the list the trader is reading', () => {
  it('beside a list the main column is sticky and scrolls on its own; one column keeps the natural flow', () => {
    const rule = ui.match(/\.ui-content\[data-list\] > \.ui-main\s*\{([^}]+)\}/)?.[1] || '';
    expect(rule).toMatch(/position:\s*sticky/);
    expect(rule).toMatch(/top:\s*0/);
    expect(rule).toMatch(/max-height:\s*var\(--ui-scroller-h/);
    expect(rule).toMatch(/overflow-y:\s*auto/);
    const phone = ui.slice(ui.indexOf('@media (max-width: 599px)'));
    expect(phone).toMatch(/\.ui-content\[data-list\] > \.ui-main\s*\{[^}]*position:\s*static/);
  });
  it('the page moves only when the case head is out of view', () => {
    const view = {top: 64, bottom: 998};
    expect(caseRevealDelta(view, {top: 80})).toBe(0);        // sticky case already in view: no jump
    expect(caseRevealDelta(view, {top: 1500})).toBe(1436);   // one-column width, case below the fold
    expect(caseRevealDelta(view, {top: -300})).toBe(-364);   // case above the view
    expect(caseRevealDelta(null, {top: 5})).toBe(0);
  });
});
