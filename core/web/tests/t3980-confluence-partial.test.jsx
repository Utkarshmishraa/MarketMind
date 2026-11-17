// T-3980 (live 17 Nov 2026, BANKEX): a partial or other-expiry confluence read gives no strong word and no full
// score on the Option chain page. SIMULATED fixtures.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {ConfluenceSummary, confluenceLean} from '../components/market-insight/OptionConfluenceTab.jsx';
import * as F from './market-insight-fixtures.js';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

const partialRead = (summary, extra = {}) => ({...F.CONFLUENCE, symbol: 'BANKEX', status: 'PARTIAL', expiry: '2026-11-26',
  summary: {...F.CONFLUENCE.summary, overall_bias: 'STRONG BULLISH', confluence_score: 100, ...summary}, ...extra});

describe('T-3980: a partial or other-expiry confluence read gives no strong word and no full score', () => {
  it('the service says PARTIAL: no score, the parts read are named', () => {
    const t = text(renderWithQuery(<ConfluenceSummary data={partialRead({overall_bias: 'PARTIAL', confluence_score: null, components_read: 4, components_total: 9})} />));
    expect(t).toContain('Partial read');
    expect(t).toContain('4 of 9 parts read');
    expect(t).not.toMatch(/STRONG|Strong|100\.0/);
  });
  it('an older answer that is PARTIAL loses the STRONG word (old code drew STRONG BULLISH 100.0)', () => {
    const comps = [...Array(9)].map((_, i) => ({id: `c${i}`, status: i < 4 ? 'OK' : 'INSUFFICIENT_DATA'}));
    const lean = confluenceLean(partialRead({components: comps}));
    expect(lean.word).toBe('BULLISH');
    expect(lean.note).toBe('Partial: 4 of 9 parts read');
    expect(text(renderWithQuery(<ConfluenceSummary data={partialRead({components: comps})} />))).not.toMatch(/Strong/i);
  });
  it('a read on another expiry than the page nearest gives no word', () => {
    const data = partialRead({}, {status: 'OK', expiry: '2026-12-31'});
    const lean = confluenceLean(data, '2026-11-26');
    expect(lean.word).toBe('Not shown');
    expect(lean.score).toBeNull();
    expect(text(renderWithQuery(<ConfluenceSummary data={data} nearest="2026-11-26" />))).toContain('not the nearest');
  });
  it('a full read keeps its word and score', () => {
    expect(confluenceLean(F.CONFLUENCE, '2026-10-13')).toEqual({word: 'BULLISH', score: 62.5, tone: 'bull', note: ''});
  });
});
