// T-3799 (owner 17 Nov 2026: "many places new indices are still missing"): the Option chain page's index pickers (Option
// chart, Confluence, Price vs OI, Smart OI, the Direction by index rows and a ?index= link) offer every index with a
// recorded chain of the ONE index list (lib/indices.js CHAIN_INDEX_LIST), never a second hard-coded four; the ATM ± 2
// table offers the indices its read serves (a button for an index the read lacks would silently draw another index's
// matrix). Fails on the old code: labels.js SYMBOLS and model.js parseDeepLink named NIFTY, BANKNIFTY, FINNIFTY,
// MIDCPNIFTY only, and the ATM table offered those four whatever it was served. SIMULATED fixtures.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import AtmSignalsTable from '../components/market-insight/AtmSignalsTable.jsx';
import {OptionChartView} from '../components/market-insight/OptionChartTab.jsx';
import {SYMBOLS} from '../components/market-insight/lib/labels.js';
import {parseDeepLink} from '../components/market-insight/model.js';
import {CHAIN_INDEX_LIST, INDEX_ROOTS, indexName} from '../lib/indices.js';
import * as F from './market-insight-fixtures.js';

const base = {session: F.OPEN, now: F.NOW};
const noop = () => {};
const pills = (html, label) => {
  const at = html.indexOf(`aria-label="${label}"`);
  const group = html.slice(at, html.indexOf('</div>', at) > 0 ? html.indexOf('</div>', at) : undefined);
  return [...group.matchAll(/<button[^>]*>([^<]+)<\/button>/g)].map(m => m[1]);
};

describe('the Option chain index pickers follow the one index list', () => {
  it('every index with a recorded chain, in list order, SENSEX and BANKEX included', () => {
    expect(SYMBOLS).toEqual(CHAIN_INDEX_LIST.map(i => i.symbol));
    expect(SYMBOLS.length).toBeGreaterThan(4);
    for (const s of ['SENSEX', 'BANKEX', 'NIFTYFPI']) expect(SYMBOLS).toContain(s);
    expect(SYMBOLS.every(s => INDEX_ROOTS.includes(s))).toBe(true);
  });
  it('a ?index= link opens any index of the list (Home links Option chain to the chosen index)', () => {
    expect(parseDeepLink({index: 'sensex'}).index).toBe('SENSEX');
    expect(parseDeepLink({index: 'BANKEX', view: 'pvo', date: '2026-11-16'}).pvo).toMatchObject({date: '2026-11-16'});
    expect(parseDeepLink({index: 'FOO'}).index).toBeNull();
  });
  it('the Option chart picker offers the list', () => {
    const html = renderWithQuery(<OptionChartView symbol="SENSEX" setSymbol={noop} optionType="CE" setOptionType={noop} strike={25000} setStrike={noop}
      active={F.q(F.ACTIVE)} candles={F.q(F.CANDLES)} atm={F.q(F.ATM)} {...base} />);
    expect(pills(html, 'Option chart index')).toEqual(SYMBOLS.map(x => indexName(x)));   // T-3813: display names
  });
  it('the ATM ± 2 table shows the page index (T-4052: no picker of its own) and counts the indices its read serves', () => {
    const html = renderWithQuery(<AtmSignalsTable data={F.ATM} loading={false} symbol="BANKNIFTY" {...base} />);
    const served = F.ATM.data.map(e => e.symbol);
    expect(served).toEqual(['NIFTY', 'BANKNIFTY']);
    expect(html).not.toContain('aria-label="ATM signals index"');
    expect(html).toContain(`${indexName('BANKNIFTY')} · read`);
    expect(html).toContain(`Top rule matches (${served.length} indices)`);
  });
});
