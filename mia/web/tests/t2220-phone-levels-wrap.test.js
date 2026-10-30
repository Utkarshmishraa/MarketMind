// T-2220 (live 29 Oct 10:29 IST, 384 px): the open row's levels line on Trades ('Avg 472.80 (Kite 472.80) · Stop 400.65
// (MIA rule) · T1 522.35 · R +0.34') ended in an ellipsis (clientWidth 341 vs scrollWidth 365), hiding the trade R:
// every `.lrow > span` is one clipped line and T-2047 unclipped only the summary and tags on a phone. On the one phone
// query the levels line wraps like them; nothing on it is clipped. Fails on the old stylesheet. No pixels.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {phoneMediaQuery} from '../lib/ui-core/breakpoint.js';

const css = readFileSync(path.join(__dirname, '..', 'components/personal/PersonalTrades.module.css'), 'utf8');
// every phone @media block of the stylesheet (balanced braces), joined
function phoneBlocks() {
  const head = `@media ${phoneMediaQuery(LAYOUT)} {`;
  const out = [];
  for (let at = css.indexOf(head); at > -1; at = css.indexOf(head, at + 1)) {
    let depth = 0;
    for (let i = css.indexOf('{', at); i < css.length; i += 1) {
      if (css[i] === '{') depth += 1;
      if (css[i] === '}' && --depth === 0) { out.push(css.slice(css.indexOf('{', at) + 1, i).replace(/\/\*[\s\S]*?\*\//g, '')); break; }
    }
  }
  return out.join('\n');
}
// the declarations of every rule in `block` whose selector list names `selector`
const declsFor = (block, selector) => [...block.matchAll(/([^{}]+)\{([^}]*)\}/g)]
  .filter(m => m[1].split(',').map(s => s.trim()).includes(selector)).map(m => m[2]).join(';');

describe('T-2220 phone: the open row levels line wraps, the trade R is never cut', () => {
  it('384 and 411 px phones are inside the one phone query', () => {
    for (const w of [384, 411]) expect(w).toBeLessThanOrEqual(LAYOUT.bp.phone.maxWidth);
  });
  it('the levels line wraps across the row on a phone: white-space normal, nothing hidden, no ellipsis', () => {
    const d = declsFor(phoneBlocks(), '.lrow > .llevels');
    expect(d).toMatch(/white-space:\s*normal/);
    expect(d).toMatch(/overflow:\s*visible/);
    expect(d).toMatch(/text-overflow:\s*clip/);
    expect(d).toMatch(/overflow-wrap:\s*break-word/);   // T-2357: wraps between words, not inside them
    expect(d).toMatch(/grid-column:\s*1 \/ -1/);
  });
});
