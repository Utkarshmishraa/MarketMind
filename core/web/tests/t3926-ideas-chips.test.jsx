// T-3926 (live 17 Nov 2026, Ideas, kind Index options, 29 ideas): the underlying chips were NIFTY 50 3, Bank NIFTY 5,
// Fin NIFTY 4, Midcap NIFTY 3 and BANKEX 8 (23 of 29): SENSEX (3 ideas) and NIFTY Next 50 had no chip and were reachable
// only by typing a raw code in the find box; and the side chips vanished when NIFTY 50, Bank NIFTY, Fin NIFTY or BANKEX
// was chosen but showed for Midcap NIFTY.
// Fails on the old code: underControl cut every kind to the five underlyings with the most ideas, the watched indices
// included; the find list offered raw codes; the side row was decided on the rows under the chosen underlying.
// Fixed rows, no clock, no browser, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import KindSwitcher from '../components/desk/KindSwitcher.jsx';
import {kindCatalogue, kindCounts, kindSections, sideChips, underChips, underControl, visibleSides} from '../components/desk/kinds.js';

const WATCHED = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50', 'SENSEX', 'BANKEX'];
const CAT = kindCatalogue({kinds: [{id: 'index_options', title: 'Index options', watches: 'Watches the indices.', covers: WATCHED,
  sides: [{id: 'call', label: 'Buy calls', produced: true}, {id: 'put', label: 'Buy puts', produced: true},
    {id: 'sell', label: 'Sell options', produced: false, line: 'MarketMind does not produce these yet.'}]}]});
const idea = (under, i, side = 'call') => ({key: `idea:${under}:${side}:${i}`, band: 'watch', kind: 'idea', idea_kind: 'index_options',
  label: `Buy ${under} NOV ${side === 'call' ? 'CE' : 'PE'}`, side, underlying: under});
const level = under => ({key: `level:${under}`, band: 'watch', kind: 'level', idea_kind: 'index_options', label: under, side: null, underlying: under});
// the live shape: every watched index has its level row; ideas: NIFTY 2, BANKNIFTY 4, FINNIFTY 3, MIDCPNIFTY 2 (one a put),
// NIFTYNXT50 0, SENSEX 2, BANKEX 7; two recorded indices not watched yet have one row each
const ROWS = [...WATCHED.map(level), level('NIFTYFPI'), level('SENSEX50'),
  ...[['NIFTY', 2], ['BANKNIFTY', 4], ['FINNIFTY', 3], ['SENSEX', 2], ['BANKEX', 7]].flatMap(([u, n]) => Array.from({length: n}, (_, i) => idea(u, i))),
  idea('MIDCPNIFTY', 0), idea('MIDCPNIFTY', 1, 'put')];
const SECTIONS = [{id: 'watch', rows: ROWS}];
const draw = (props = {}) => renderToStaticMarkup(<KindSwitcher sections={SECTIONS} catalogue={CAT} kind="index_options" onChoose={() => {}} {...props} />);
const attrs = (html, name) => [...html.matchAll(new RegExp(`data-${name}="([^"]+)"`, 'g'))].map(m => m[1]);

describe('every watched index with ideas has its chip', () => {
  it('draws all seven watched indices, SENSEX and NIFTY Next 50 included; the indices beyond them are in the find box', () => {
    const control = underControl(underChips(SECTIONS, CAT, 'index_options'));
    expect(control.chips.map(u => u.id)).toEqual(WATCHED);                     // old: five of them
    expect(Object.fromEntries(control.chips.map(u => [u.id, u.n]))).toMatchObject({SENSEX: 3, NIFTYNXT50: 1, BANKEX: 8});
    const html = draw();
    expect(attrs(html, 'under')).toEqual(['all', ...WATCHED]);
    expect(html).toContain('placeholder="Find an index: 9 with ideas"');
  });

  it('the chip counts and the find-only names add up to the kind count', () => {
    const control = underControl(underChips(SECTIONS, CAT, 'index_options'));
    const chipIds = new Set(control.chips.map(u => u.id));
    const beyond = control.find.filter(u => !chipIds.has(u.id));
    expect(beyond.map(u => u.id)).toEqual(['NIFTYFPI', 'SENSEX50']);
    const total = control.chips.reduce((n, u) => n + u.n, 0) + beyond.reduce((n, u) => n + u.n, 0);
    expect(total).toBe(kindCounts(SECTIONS).index_options);
    expect(total).toBe(ROWS.length);
  });

  it('the find list offers each index by the name the page writes, and a find-only choice is one removable chip', () => {
    const html = draw();
    expect(html).toContain('value="NIFTY FPI 150"');
    expect(html).toContain('label="NIFTY FPI 150 · 1"');
    expect(html).toContain('value="NIFTY Next 50"');
    expect(html).not.toContain('value="NIFTYNXT50"');                           // old: the raw code was the value
    const picked = draw({under: 'SENSEX50'});
    expect(picked).toMatch(/data-testid="desk-under-picked"[^>]*>SENSEX 50 <span class="num">1<\/span> ×/);
  });

  it('a kind with nothing watched keeps the top five and the find box (Stock options)', () => {
    const many = Array.from({length: 9}, (_, i) => ({id: `S${i}`, label: `S${i}`, n: 9 - i}));
    const control = underControl(many);
    expect(control.chips.map(u => u.id)).toEqual(['S0', 'S1', 'S2', 'S3', 'S4']);
    expect(control.find).toHaveLength(9);
  });
});

describe('the side chips stay under an underlying choice', () => {
  it('draws the same sides whichever index is chosen, with the counts under that index', () => {
    const sides = html => attrs(html, 'side');
    expect(sides(draw())).toEqual(['all', 'call', 'put']);
    expect(sides(draw({under: 'MIDCPNIFTY'}))).toEqual(['all', 'call', 'put']);
    const banknifty = draw({under: 'BANKNIFTY'});                               // only calls here: old code drew no side row
    expect(sides(banknifty)).toEqual(['all', 'call', 'put']);
    const kindWide = sideChips(SECTIONS, CAT, 'index_options', 'all').chips;
    const under = sideChips(SECTIONS, CAT, 'index_options', 'BANKNIFTY').chips;
    expect(visibleSides(under, 'all', kindWide).map(c => [c.id, c.n])).toEqual([['call', 4], ['put', 0]]);
    expect(visibleSides(under, 'all')).toEqual([]);                             // the old rule, on the chosen index alone
    expect(kindSections(SECTIONS, 'index_options', 'put', 'BANKNIFTY')[0].rows).toHaveLength(0);
  });

  it('a kind with one side only still draws no side row', () => {
    const calls = [{id: 'watch', rows: ROWS.filter(r => r.side !== 'put')}];
    const html = renderToStaticMarkup(<KindSwitcher sections={calls} catalogue={CAT} kind="index_options" under="NIFTY" onChoose={() => {}} />);
    expect(html).not.toContain('data-testid="desk-side-chips"');
  });
});
