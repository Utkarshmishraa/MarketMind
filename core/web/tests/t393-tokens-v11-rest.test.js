import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const read = (relative) => readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');
const sharedUi = read('../lib/ui-core/ui.css');
// T-1486 / T-1637 / R11-34: the colour copies are gone (every module aliases the generated UI tokens: tests/t1486-chart-tokens.test.js,
// tests/t1637-page-tokens.test.js, tests/t1057-shared-palette.test.js); the target sizes below stay.

for (const [module, selector] of [
  ['chart/LiveChart.module.css', 'why'],
  ['settings/Settings.module.css', 'why'],
  ['shell/Shell.module.css', 'chipBtn'],   // T-3410: the header's Kite chip and Status button (the old "?" is gone)
]) {
  describe(`${module} ${selector} target`, () => {
    const css = read(`../components/${module}`);
    const base = css.match(new RegExp(`\\.${selector}\\s*\\{([^}]+)\\}`))?.[1] ?? '';
    // T-2971: the least height is the one control height (lib/ui-core/ui.css --ctl-h, at least WCAG 2.5.8's 24 px), no copy
    it('has a 24 px minimum target', () => {
      expect(base).toMatch(/min-height:\s*var\(--ctl-h\)/);
      expect(Number(sharedUi.match(/--ctl-h: (\d+)px;/)[1])).toBeGreaterThanOrEqual(24);
    });
  });
}

describe('shared coarse-pointer target floor', () => {
  it('applies the shared touch token to every interactive control', () => {
    expect(sharedUi).toMatch(/@media \(pointer:\s*coarse\)[\s\S]*:where\([\s\S]*button[\s\S]*\)[\s\S]*min-height:\s*var\(--tap-min\)\s*!important;\s*min-width:\s*var\(--tap-min\)\s*!important;/);
  });
});
