// UI WP-2 (owner review spec 17 Nov 2026, Charts CH2 CH3 CH4 CH8): the side cards never wait on the canvas paint (a
// page in a background tab is never painted, so "Loading levels / high-low / ideas" stood all evening); the Levels list
// says "Yesterday high", the code in the tooltip; session markers are days, never ISO; on a phone the index chips are
// one select. Fails on the old code: the loading cards followed the paint, the list drew PDH, the marker read
// "SESSION 2026-10-19", no select. SIMULATED candles, fixed dates.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {contextWaits} from '../components/chart/ChartsView';
import {LevelsCard, HighLowCard} from '../components/chart/ChartCards';
import {levelName} from '../components/chart/display';
import {PickBar} from '../components/chart/ChartToolbar';
import {nearestLevel} from '../components/chart/chart-kpis';
import {railGroups, railRowFace} from '../components/chart/ChartRail';

const why = {levels: 'x', average: 'y'};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('Charts off-market (CH2)', () => {
  it('the side cards wait only for the candle read, never for the paint', () => {
    expect(contextWaits({empty: {kind: 'loading'}, closed: []})).toBe(true);
    expect(contextWaits({empty: null, closed: [{time: 1}]})).toBe(false);
  });
  it('the high-low card shows the last session\'s values labelled closed, never a loading line', () => {
    const html = renderToStaticMarkup(<HighLowCard facts={{high: 105, low: 99, range: 6, open: 100, close: 103, volume: 30}} loading={false} closed />);
    expect(html).toContain('data-testid="live-chart-closed-chip"');
    expect(text(html)).not.toMatch(/Loading/);
  });
});

describe('Levels in plain words (CH3)', () => {
  it('names every market level code; the code is the tooltip', () => {
    for (const [code, name] of [['PDH 1,412.5', 'Yesterday high'], ['ORL 99', 'Opening range low'], ['20D H 120', '20-day high before today'], ['52W L 80', '52-week low before today'], ['SWING H 101', 'Swing high']])
      expect(levelName(code).name).toBe(name);
    expect(levelName('ENTRY 120')).toEqual({name: 'ENTRY 120', code: null});
    const html = renderToStaticMarkup(<LevelsCard lines={[{id: 'a', group: 'prev', title: 'PDH 108', price: 108, source: 'previous session'}]} mineNotes={[]} why={why} onFocusLevel={() => {}} />);
    expect(text(html)).toContain('Yesterday high');
    expect(text(html)).not.toMatch(/\bPDH\b/);
    expect(html).toContain('title="PDH · previous session"');
  });
  it('the nearest level tile skips the chart\'s own range lines', () => {
    const lines = [{title: 'RNG H 104', price: 104, group: 'range'}, {title: 'PDH 108', price: 108, group: 'prev'}];
    expect(nearestLevel(lines, 103, 1)).toMatchObject({price: 108, name: 'Yesterday high'});
    expect(nearestLevel(lines, 103, -1)).toBeNull();
  });
});

describe('Phone (CH8)', () => {
  it('draws one index select beside the chips (CSS shows the select on a phone)', () => {
    const html = renderToStaticMarkup(<PickBar indices={[{key: 'NIFTY', label: 'Nifty'}, {key: 'BANKNIFTY', label: 'Bank Nifty'}]} selectedKey="NIFTY" onSelect={() => {}} />);
    expect(html).toContain('data-testid="chart-index-select"');
    expect(html).toMatch(/<option value="NIFTY" selected="">Nifty<\/option>/);
  });
});

describe('Charts rail rows (CH5)', () => {
  it('a list row is its name and one side chip; a rule title heads its rows once', () => {
    expect(railRowFace({kind: 'list', label: 'INFY · PE', sub: 'Information Technology · level 1,450.55'})).toEqual({name: 'INFY', chip: 'Down', line: ''});
    expect(railRowFace({kind: 'trade', label: 'NIFTY 25000 CE', sub: 'open'})).toEqual({name: 'NIFTY 25000 CE', chip: '', line: 'open'});
    const g = railGroups([{key: 'a', group: 'Flags'}, {key: 'b', group: 'Flags'}, {key: 'c', group: 'Opening range'}]);
    expect(g.map(x => [x.group, x.items.length])).toEqual([['Flags', 2], ['Opening range', 1]]);
  });
});
