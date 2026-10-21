// T-600 (user 9 Oct 2026): the Development board was cut at the bottom with one shared scroll box; on wide screens
// each column scrolls on its own inside the full-height board, with its heading sticky.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const css = fs.readFileSync(path.join(__dirname, '..', 'components', 'DevelopmentBoard.module.css'), 'utf8');

describe('Development board columns scroll on their own (T-600)', () => {
  it('wide screens: board fills the height, columns scroll, headings stick', () => {
    const wide = css.slice(css.indexOf('@media(min-width:1200px)'));
    expect(wide).toMatch(/\.boardScroll\s*\{[^}]*overflow:hidden/);
    expect(wide).toMatch(/\.board\s*\{[^}]*height:100%[^}]*align-items:stretch/);
    expect(wide).toMatch(/\.column\s*\{[^}]*overflow-y:auto/);
    expect(wide).toMatch(/\.column h2\s*\{[^}]*position:sticky/);
  });
});
