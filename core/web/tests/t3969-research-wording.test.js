// T-3969: Research › Results 'The day against your trades' showed 'My strategies (paper) 10 trades, –' with '₹5,729'
// wrapped to the next line (a line may break between the sign and '₹'), and Research › Paper's result tiles drew 5 tiles
// in a 7-track row (auto-fill keeps empty tracks). The sign stays with its amount; the tile grid drops empty tracks.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {daySummary, keepSignWithAmount} from '../components/backtesting/my-strategy-model';
import {dayLines} from '../components/backtesting/MyStrategyCards';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const DAY = {session: '2026-11-16', sides: {my_strategies: {trades: 10, net_rupees_1_lot: -5729}, system: {trades: 19, net_rupees_1_lot: 6485},
  owner: {trades: 0, net_rupees: 0}}, strategies: []};

describe('Research wording', () => {
  it('a signed amount keeps its sign joined to the rupee sign (no line break between)', () => {
    const facts = Object.fromEntries(daySummary(DAY).map((f) => [f.key, f.value]));
    expect(facts.mine).toMatch(/^10 trades, [−-]⁠₹5,729$/);
    expect(facts.system).toMatch(/^19 trades, \+⁠₹6,485$/);
    expect(keepSignWithAmount('no amount')).toBe('no amount');
  });
  it('T-4291: the closed day\'s own trades say they are both accounts together (the Trades page shows one account)', () => {
    const day = {...DAY, sides: {...DAY.sides, owner: {trades: 23, win_pct: 60, net_rupees: 33394, label: 'Real fills'}}, overlap: {}, caught_only_by: {}};
    const facts = daySummary(day);
    expect(facts.find((f) => f.key === 'owner')).toMatchObject({label: 'Your trades, both accounts'});
    expect(dayLines(day).find((l) => l.startsWith('Your trades'))).toMatch(/^Your trades, both Kite accounts together: 23, .*The Trades page shows one account at a time\.$/);
  });
  it('the fact-tile grid drops empty tracks (tiles share the row whatever their count)', () => {
    const css = readFileSync(path.join(WEB, 'components/ui/ui.module.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    const rule = /\.tiles\s*\{[^}]*\}/.exec(css)?.[0] || '';
    expect(rule).toContain('flex-wrap');
    expect(/\.tile\s*\{[^}]*\}/.exec(css)?.[0]).toMatch(/flex: 1 /);   // a tile grows into the room a short row leaves
  });
});
