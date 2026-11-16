// R11-10 (T-2705): Holdings and Settings help say the rule in words, never a decision id.
import {describe, expect, it} from 'vitest';
import {holdingsKpis} from '../components/portfolio/holdings-template.jsx';
import {CHIP_GLOSSARY} from '../components/settings/teaching.js';

const ID = /\b(T|R|D|AT|KT)-\d{1,4}\b/;

describe('R11-10 Holdings and Settings help without ids', () => {
  it('the hidden-rupees reason on the Holdings tiles has no decision id', () => {
    const tiles = holdingsKpis({kite: null, kiteAt: null, kiteReason: 'read', broker: null, showRupees: false, closed: false});
    const text = JSON.stringify(tiles);
    expect(text).toMatch(/Rupee figures are hidden on this host \(shown on the trusted PC only\)/);
    expect(text).not.toMatch(ID);
  });
  it('every chip glossary row (its source column included) has no decision id', () => {
    for (const row of CHIP_GLOSSARY) for (const cell of row) expect(cell).not.toMatch(ID);
    expect(CHIP_GLOSSARY.find(r => r[0] === 'Warns only')[3]).toBe('owner decision: personal limits are advisory');
  });
});
