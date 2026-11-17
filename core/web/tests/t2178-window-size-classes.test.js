// T-2178 (owner 29 Oct 07:28: the OnePlus Open "still feels bloated"): measured live 698 x 616 CSS px, it got the
// one-column phone layout. Window size classes (Material 3, retrieved 29 Oct 2026): compact < 600, medium and up get
// the fitted desktop columns. A phone held sideways (800 x 384) stays a phone.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {LAYOUT} from '../lib/ui-layout.js';
import {breakpointFor, fluidCols} from '../lib/ui-core/breakpoint.js';

describe('window size classes', () => {
  it('a phone (384 x 853) is compact: the phone layout', () => {
    expect(breakpointFor(384, LAYOUT, 853)).toBe('phone');
  });
  it('a foldable open (698 x 616) is not a phone: fitted desktop columns, never narrower than a card', () => {
    expect(breakpointFor(698, LAYOUT, 616)).not.toBe('phone');
    // T-4030: its grid's own width gives its columns (one per grid.colMinW), never a card narrower than that
    const cols = fluidCols(698 - 2 * LAYOUT.pad, LAYOUT.grid.colMinW, LAYOUT.gap);
    expect(cols).toBeGreaterThanOrEqual(1);
    expect((698 - 2 * LAYOUT.pad - (cols - 1) * LAYOUT.gap) / cols).toBeGreaterThanOrEqual(LAYOUT.grid.colMinW);
  });
  it('a phone held sideways (800 x 384) stays a phone', () => {
    expect(breakpointFor(800, LAYOUT, 384)).toBe('phone');
  });
  // T-3380: a media query cannot read a token, so the stylesheet's bound is held equal to the layout config here; how the
  // tiles wrap and that their words are never cut are measured by the browser specs (t1081-phone-overflow,
  // live-23oct-clipped-text), not by the rule's text
  it('the KPI wrap block applies up to the phone landscape bound of layout.json, once', () => {
    const css = fs.readFileSync(path.join(__dirname, '..', 'lib/ui-core/ui.css'), 'utf8');
    const bounds = [...css.matchAll(/@media \(max-width: (\d+)px\) \{\s*\.ui-kpis \{/g)].map(m => Number(m[1]));
    expect(bounds).toEqual([LAYOUT.bp.phone.landscapeMaxWidth]);
  });
});
