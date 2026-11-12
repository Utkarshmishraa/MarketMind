import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { LAYOUT } from '../lib/ui-layout.js';

// T-3306 (T-3208 layout shift): the KPI age chip sat at min-width 0 in a space-between row, so its words arriving moved
// the label 47 px; and the session chip's 25ch was short of 'IN SESSION · 3 h 19 min left' (28 characters). Both widths
// come from core/config/ui/layout.json through the generated tokens. Fails on the old values.
const ROOT = join(__dirname, '..');
const tokens = readFileSync(join(ROOT, 'app', 'ui-tokens.css'), 'utf8');
const ui = readFileSync(join(ROOT, 'lib', 'ui-core', 'ui.css'), 'utf8');

describe('T-3306 status words keep their room from the first frame', () => {
  it('the session chip fits its longest usual words', () => {
    expect(LAYOUT.header.chipCh.phase).toBeGreaterThanOrEqual('IN SESSION · 3 h 19 min left'.length);
    expect(tokens).toContain(`--chip-phase-w: ${LAYOUT.header.chipCh.phase}ch;`);
  });
  it('the KPI age chip reserves its width from layout.json, never min-width 0', () => {
    expect(LAYOUT.kpiAgeCh).toBeGreaterThanOrEqual('STALE · 12 min'.length);
    expect(tokens).toContain(`--kpi-age-w: min(${LAYOUT.kpiAgeCh}ch, ${LAYOUT.kpiAgeMaxPct}%);`);
    const start = ui.indexOf('.ui-kpi-age {');
    const rule = ui.slice(start, ui.indexOf('}', start));
    expect(rule).toContain('min-width: var(--kpi-age-w)');
    expect(rule).not.toMatch(/min-width: 0/);
  });
});
