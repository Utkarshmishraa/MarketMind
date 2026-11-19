// T-3971: the Development board drew five columns at 1920 px (its own minmax(240px) / minmax(320px) grids) while the
// card rule (layout.json grid._cols) is 3 per screen, 4 at most, fluid from the width. The board's sections and its All
// tickets cards now take the shared tokens: no column under --col-min-w and never more than --cols-max. Reads the CSS
// rule (no pixel values locked here).
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const css = readFileSync(path.join(WEB, 'components/DevelopmentBoard.module.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const rule = (sel) => css.split('}').filter((r) => r.split('{')[0].split(',').map((s) => s.trim()).includes(sel)).join('}');

describe('the Development board follows the one card-column rule', () => {
  it('sections and ticket cards draw at most --cols-max columns of at least --col-min-w', () => {
    const shared = rule('.panels');
    expect(shared).toContain('var(--col-min-w)');
    expect(shared).toContain('var(--cols-max)');
    for (const sel of ['.panels', '.rows']) {
      const grids = rule(sel).match(/grid-template-columns:[^;}]*/g) || [];
      expect(grids.length, sel).toBeGreaterThan(0);
      for (const g of grids) {
        expect(g, sel).toContain('var(--board-col)');
        expect(g, sel).not.toMatch(/\d+px/);
      }
    }
  });
});
