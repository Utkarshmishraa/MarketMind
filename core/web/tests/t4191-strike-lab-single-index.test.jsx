// T-4191 (live 19 Nov 2026, Option chain · NIFTY FPI 150): the Strike build-up lab drew a second panel, "strike quadrant"
// with no index name, holding NIFTY 50's strikes (ATM 25,500). Root cause: the lab always built two columns and read
// symbols[1] of the page's group; an index that is in no pair has one symbol, and the read of `undefined` falls back to
// NIFTY. Fails on the old code: two panels and a NIFTY read. Mocked reads, no network, no clock.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';

const reads = [];
vi.mock('@/hooks/useMarketInsight', async importOriginal => {
  const real = await importOriginal();
  return {...real, useInsight: options => { reads.push({key: JSON.stringify(options.queryKey), enabled: options.enabled}); return {data: null, error: '', loading: false, at: null, reload: () => {}}; }};
});
const {default: StrikeLabTab} = await import('../components/market-insight/StrikeLabTab.jsx');
const {ConfluenceSummary} = await import('../components/market-insight/OptionConfluenceTab.jsx');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const session = {is_market_open: false};

describe('Option chain: the strike lab of an index in no pair', () => {
  it('draws one panel under its own name and reads no other index', () => {
    reads.length = 0;
    const html = text(renderWithQuery(<StrikeLabTab symbols={['NIFTYFPI']} session={session} now={Date.parse('2026-11-19T11:30:00Z')} />));
    expect(html.match(/strike quadrant/g)).toHaveLength(1);
    expect(html).toContain('NIFTY FPI 150 strike quadrant');
    const asked = reads.filter(r => r.enabled !== false).map(r => r.key);
    expect(asked.length).toBeGreaterThan(0);
    expect(asked.some(k => /"NIFTY"/.test(k))).toBe(false);   // nothing read for NIFTY 50
  });

  it('a pair still draws both panels, each under its own name', () => {
    reads.length = 0;
    const html = text(renderWithQuery(<StrikeLabTab symbols={['NIFTY', 'BANKNIFTY']} session={session} now={Date.parse('2026-11-19T11:30:00Z')} />));
    expect(html).toContain('NIFTY 50 strike quadrant');
    expect(html).toContain('Bank NIFTY strike quadrant');
  });
});

describe('Option chain: one strike with the most puts and the most calls', () => {
  const summary = (support, resistance) => text(renderWithQuery(<ConfluenceSummary data={{symbol: 'NIFTYFPI', range: 2, atm_strike: 1610, summary: {strong_support: support, strong_resistance: resistance}}} />));
  it('is said once, not as "1570 / 1570" with a put and a call line', () => {
    const same = summary(1570, 1570);
    expect(same).not.toMatch(/1,?570 \/ 1,?570/);
    expect(same).toContain('Puts and calls are both most open at this one strike');
    expect(same).not.toMatch(/Puts: 1,?570/);
  });
  it('two different strikes keep both', () => {
    const two = summary(1570, 1650);
    expect(two).toMatch(/1,?570 \/ 1,?650/);
    expect(two).toMatch(/Puts: 1,?570/);
  });
});
