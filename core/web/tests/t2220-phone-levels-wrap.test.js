// T-2220 (live 29 Oct 10:29 IST, 384 px): the open row's levels line on Trades ended in an ellipsis, hiding the trade R:
// every `.lrow > span` is one clipped line. Owner 5 Nov 2026 (the open card, PersonalTrades.jsx OpenCard): the levels
// line is gone (levels live in Targets & stop) and every line of the open card wraps at every width; nothing on it is
// clipped or ends in an ellipsis. Fails on a stylesheet that clips the card's lines. No pixels.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';

const css = readFileSync(path.join(__dirname, '..', 'components/personal/PersonalTrades.module.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
// the declarations of every top-level rule whose selector list names `selector`
const declsFor = (selector) => [...css.matchAll(/([^{}@]+)\{([^}]*)\}/g)]
  .filter(m => m[1].split(',').map(s => s.trim()).includes(selector)).map(m => m[2]).join(';');

describe('T-2220 / owner 5 Nov: the open card wraps, nothing on it is cut', () => {
  it('384 and 411 px phones are inside the one phone query', () => {
    for (const w of [384, 411]) expect(w).toBeLessThanOrEqual(LAYOUT.bp.phone.maxWidth);
  });
  it('every line of the open card wraps: white-space normal, nothing hidden, no ellipsis', () => {
    const d = declsFor('.ocard > span');
    expect(d).toMatch(/white-space:\s*normal/);
    expect(d).toMatch(/overflow:\s*visible/);
    expect(d).toMatch(/text-overflow:\s*clip/);
    expect(css).not.toMatch(/\.llevels/);   // the levels line is retired with its rules
  });
});
