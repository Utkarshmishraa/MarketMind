// T-3969: Research › Results 'The day against your trades' showed 'My strategies (paper) 10 trades, –' with '₹5,729'
// wrapped to the next line (a line may break between the sign and '₹'), and Research › Paper's result tiles drew 5 tiles
// in a 7-track row (auto-fill keeps empty tracks). The sign stays with its amount; the tile grid drops empty tracks.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const DAY = {session: '2026-11-16', sides: {my_strategies: {trades: 10, net_rupees_1_lot: -5729}, system: {trades: 19, net_rupees_1_lot: 6485},
  owner: {trades: 0, net_rupees: 0}}, strategies: []};

describe('Research wording', () => {
  it('the fact-tile grid drops empty tracks (tiles share the row whatever their count)', () => {
    const css = readFileSync(path.join(WEB, 'components/ui/ui.module.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    const rule = /\.tiles\s*\{[^}]*\}/.exec(css)?.[0] || '';
    expect(rule).toContain('flex-wrap');
    expect(/\.tile\s*\{[^}]*\}/.exec(css)?.[0]).toMatch(/flex: 1 /);   // a tile grows into the room a short row leaves
  });
});
