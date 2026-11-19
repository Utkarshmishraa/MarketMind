// T-4002 (live 17 Nov 2026, Option chain at 1920 px): the 'Where readings agree' tiles ran their readings together
// ('Price against max pain: AboveBetween the largest put and call strikes: 72%', 'Calls: ... (₹199.90 Cr)Puts: ...') and
// the puts-vs-calls tile put the whole chain's word beside the near ratio ('0.77 · nearest ±5 strikes: 1.25 · more calls'
// while the near ratio says more puts). Root causes: each reading was an inline span with nothing between them, and
// one word was written after both ratios. Fails on the old code: no block per reading; the near ratio had no word.
// SIMULATED fixtures, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ConfluenceSummary} from '../components/market-insight/OptionConfluenceTab';
import {optionsKpis, pcrLine} from '../components/market-insight/options-model';
import * as F from './market-insight-fixtures';

// the text as a reader gets it: a block element starts a new line, an inline one does not
const BLOCK = /<\/?(?:div|p|li|section|h\d|dt|dd)[^>]*>/g;
const readLines = html => html.replace(BLOCK, '\n').replace(/<[^>]+>/g, '').replace(/&amp;/g, '&').split('\n').map(l => l.trim()).filter(Boolean);

describe('T-4002 each reading under a tile is its own line', () => {
  const html = renderToStaticMarkup(<ConfluenceSummary data={F.CONFLUENCE} />);
  const lines = readLines(html);
  it('max pain and the walls: two lines, never run together', () => {
    const pain = lines.find(l => l.startsWith('Price against max pain:'));
    const walls = lines.find(l => l.startsWith('Between the largest put and call strikes:'));
    expect(pain).toBeTruthy();
    expect(walls).toBeTruthy();
    expect(pain).not.toContain('Between');
  });
  it('the near ratio, the change, calls and puts, trend line and strength: a line each', () => {
    expect(lines.find(l => l.startsWith('Puts vs calls, near the price'))).not.toContain('Change in open puts');
    expect(lines.some(l => l.startsWith('Change in open puts minus calls:'))).toBe(true);
    expect(lines.filter(l => /^Calls: /.test(l)).every(l => !/Puts: /.test(l))).toBe(true);
    expect(lines.some(l => /^Puts: /.test(l))).toBe(true);
    expect(lines.find(l => l.startsWith('Trend line:'))).not.toContain('Trend strength');
    expect(lines.some(l => l.startsWith('Trend strength:'))).toBe(true);
  });
  it('no line holds two readings (a "label: value" pair twice)', () => {
    const under = [...html.matchAll(/data-tile-line="[^"]*"[^>]*>([\s\S]*?)<\/div>/g)].map(m => m[1].replace(/<[^>]+>/g, ''));
    expect(under.length).toBeGreaterThanOrEqual(8);
    for (const l of under) expect(l).not.toMatch(/[a-z%)\d][A-Z][a-z]+[^:]*: .*: /);
  });
});

describe('T-4002 each puts-vs-calls ratio carries its own word', () => {
  it('the live case: more calls over the whole chain, more puts near the price', () => {
    expect(pcrLine(0.77, 1.25)).toBe('more calls · nearest ±5 strikes: 1.25 (more puts)');
    expect(pcrLine(1.12, 0.94)).toBe('more puts · nearest ±5 strikes: 0.94 (more calls)');
    expect(pcrLine(1.0, 1.0)).toBe('even · nearest ±5 strikes: 1.00 (even)');
  });
  it('without the near ratio only the whole chain is worded; without either, nothing', () => {
    expect(pcrLine(0.77, null)).toBe('more calls');
    expect(pcrLine(null, null)).toBe('');
  });
  it('the tile says it this way', () => {
    const kpis = optionsKpis({symbol: 'MIDCPNIFTY', oiQuery: {data: {...F.OI, pcr: 0.77, pcr_atm_5: 1.25}, error: '', loading: false}});
    const tile = kpis.find(k => k.id === 'pcr');
    expect(tile.value).toBe('0.77');
    expect(tile.change).toBe('more calls · nearest ±5 strikes: 1.25 (more puts)');
    expect(tile.change).not.toMatch(/1\.25 · more calls/);
  });
});
