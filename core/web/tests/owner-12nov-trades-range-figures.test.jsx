// Owner 12 Nov 2026: the Trades figures for a range read as a wall of text ("Expectancy (₹, net) — needs n ≥ 20 (have 9)",
// "n=9", "95% 19% to 73%" under every value). Now an early figure is shown with a small "early · 9 of 20" mark, the win
// rate is a won / lost bar, the notes (n, 95% range) sit in the tile's tooltip, and money is toned. Fixed SIMULATED
// figures, static render, no pixels. Fails on the old code: a dash and a "needs n ≥ 20" sentence, n= notes on screen.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const {default: Performance, metricText} = await import('../components/trades/Performance.jsx');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
const PERF = {
  figures: {net_pnl: {value: 80049, n: 9, n_missing_costs: 0, partial_value: 80049},
    win_rate: {value: 0.4444, n: 9, ci95: [0.1888, 0.7333], headline: false, min_n: 20},
    expectancy: {value: null, n: 9, reason: 'LOW_SAMPLE', min_n: 20, provisional_value: 8894.33},
    expectancy_r: {value: null, n: 9, reason: 'LOW_SAMPLE', min_n: 20, provisional_value: 0.42},
    profit_factor: {value: null, n: 9, reason: 'LOW_SAMPLE', min_n: 20, provisional_value: 3.1},
    charges: {value: 1433.75, n: 9, drag_pct_of_gross: 1.53}},
  max_drawdown: {value: -3890.05, n: 9}, streaks: {longest_loss: 4, n: 9}, r_unknown: 0, equity: [], days: []};
const html = renderToStaticMarkup(<Performance perf={PERF} initialOpen={false} />);
const t = text(html);
const tile = label => html.split('data-testid="perf-kpi"').find(part => part.includes(`>${label}</span>`)) || '';   // the shared StatTile

describe('owner 12 Nov: the range figures are short and visual', () => {
  it('an early figure is shown with its small early mark, never a dash and a sentence', () => {
    expect(t).toContain('Average per trade, after charges +₹8,894.33 early · 9 of 20');   // T-3811: plain labels
    expect(t).toContain('Won for each ₹1 lost ₹3.10 early · 9 of 20');
    expect(t).toContain('Average per trade, in R +0.42 R early · 9 of 20');
    expect(t).not.toContain('needs n');
    expect(tile('Won for each ₹1 lost')).toContain('data-tone="mute"');
    expect(metricText(PERF.figures.expectancy).early).toEqual({n: 9, min: 20});
  });
  it('the notes sit in the tooltip, not on screen', () => {
    expect(t).not.toMatch(/n=\d/);
    expect(t).not.toContain('95%');
    expect(tile('Win rate')).toMatch(/title="Early figure from 9 trades; 20 needed for a firm one · 95% range 19% to 73%"/);
    expect((html.match(/<small>/g) || []).length).toBeLessThanOrEqual(3);
  });
  it('win rate is a won / lost bar; money is toned, drawdown red', () => {
    expect(tile('Win rate')).toContain('data-testid="win-bar"');
    expect(t).toContain('Win rate 44% early · 9 of 20 4 won · 5 lost');
    expect(html).toMatch(/data-tone="up">\+₹80,049\.00/);
    expect(tile('Max drawdown')).toMatch(/data-tone="down">−₹3,890\.05/);
    expect(t).toContain('Charges ₹1,433.75 1.53% of gross');
  });
  it('a LOW_SAMPLE figure the service did not send stays a dash with its mark', () => {
    const m = metricText({value: null, n: 3, reason: 'LOW_SAMPLE', min_n: 20}, v => String(v));
    expect(m.value).toBe('—');
    expect(m.early).toEqual({n: 3, min: 20});
  });
});
