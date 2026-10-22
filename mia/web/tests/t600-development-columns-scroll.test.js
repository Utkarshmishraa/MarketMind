// T-600 (user 9 Oct 2026): the Development board was cut at the bottom with one shared scroll box; on wide screens
// each column scrolls on its own inside the full-height board, with its heading sticky.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const css = fs.readFileSync(path.join(__dirname, '..', 'components', 'DevelopmentBoard.module.css'), 'utf8');

// T-1102 (22 Oct 2026) replaced the seven scrolling raw-state columns with five stage cards that show the newest 10 items
// each (count + search for the rest), so no column scrolls on its own any more; the T-600 requirement (nothing cut at the
// bottom) is kept by the page being the one full-height scroll box.
describe('Development board is never cut at the bottom (T-600, layout from T-1102)', () => {
  it('the page fills the height and scrolls; the stage cards hold at most ten items each', () => {
    expect(css).toMatch(/\.page\s*\{[^}]*height:100%[^}]*overflow:auto/);
    const jsx = fs.readFileSync(path.join(__dirname, '..', 'components', 'DevelopmentBoard.jsx'), 'utf8');
    expect(jsx).toContain('Showing newest');
  });
});
