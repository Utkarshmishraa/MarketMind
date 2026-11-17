// T-3941 (click audit, 17 Nov 2026, in session): the Help menu (?) opened invisibly on every desktop page at 1280 and
// 1920 px: absolute inside the header bar, whose overflow: hidden keeps the header to one row, it was clipped below the
// bar (elementFromPoint in it hit the KPI tile under it). Now it is fixed to the window under the measured header and
// strip, so no ancestor clips it and the header row neither grows nor shifts. The stylesheet is read because the cause
// was a stylesheet rule (no layout engine in this test); the live check is the lead's. Fails on the old code.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(__dirname, '..');
const rule = (css, sel) => {
  const at = css.indexOf(`${sel} {`);
  return at < 0 ? '' : css.slice(at, css.indexOf('}', at) + 1);
};

describe('the Help menu is not clipped by the header bar on a desktop (T-3941)', () => {
  const css = fs.readFileSync(path.join(ROOT, 'components/shell/Shell.module.css'), 'utf8');
  it('the bar keeps its one row (overflow hidden) and the menu is fixed to the window under the header, not inside it', () => {
    expect(rule(css, '.bar')).toMatch(/overflow:\s*hidden/);   // the header row never grows or shifts
    const menu = rule(css, '.menu');
    expect(menu).toMatch(/position:\s*fixed/);   // old code: position: absolute, clipped below the 36 px bar
    expect(menu).toMatch(/top:\s*calc\(var\(--shell-chrome-h/);
    expect(menu).toMatch(/max-height:/);
  });
});
