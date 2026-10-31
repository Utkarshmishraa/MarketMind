// T-2178 (owner 29 Oct 07:28: the OnePlus Open "still feels bloated"): measured live 698 x 616 CSS px, it got the
// one-column phone layout. Window size classes (Material 3, retrieved 29 Oct 2026): compact < 600, medium and up get
// the fitted desktop columns. A phone held sideways (800 x 384) stays a phone.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {LAYOUT} from '../lib/ui-layout.js';
import {breakpointFor, fitCols, gridCols} from '../lib/ui-core/breakpoint.js';

describe('window size classes', () => {
  it('a phone (384 x 853) is compact: the phone layout', () => {
    expect(breakpointFor(384, LAYOUT, 853)).toBe('phone');
  });
  it('a foldable open (698 x 616) is not a phone: fitted desktop columns, never narrower than a card', () => {
    expect(breakpointFor(698, LAYOUT, 616)).not.toBe('phone');
    const cols = fitCols(gridCols(698, false, LAYOUT, 616), 698 - 2 * LAYOUT.pad, LAYOUT.cardMinW, LAYOUT.gap);
    expect(cols).toBeGreaterThanOrEqual(2);
  });
  it('a phone held sideways (800 x 384) stays a phone', () => {
    expect(breakpointFor(800, LAYOUT, 384)).toBe('phone');
  });
  it('up to the phone landscape bound (phones and medium screens) the KPI tiles wrap at their minimum width, label and age wrap', () => {
    const css = fs.readFileSync(path.join(__dirname, '..', 'lib/ui-core/ui.css'), 'utf8');
    const m = css.match(/@media \(max-width: (\d+)px\) \{\s*\.ui-kpis \{ grid-template-columns: repeat\(auto-fit, minmax\(min\(var\(--kpi-w\)[\s\S]*?\n\}/);
    expect(m).not.toBeNull();
    expect(Number(m[1])).toBe(LAYOUT.bp.phone.landscapeMaxWidth);
    expect(m[0]).toMatch(/\.ui-kpi-label, \.ui-kpi-age \{ overflow: visible; text-overflow: clip; \}/);
    expect(css.match(/\.ui-kpis \{ grid-template-columns: repeat\(auto-fit/g)).toHaveLength(1);   // one copy
  });
});
