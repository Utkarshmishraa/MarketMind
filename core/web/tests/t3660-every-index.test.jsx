// T-3660 (owner 16 Nov 2026: "FINNIFTY, MIDCPNIFTY, SENSEX and the other recorded indices are nowhere visible"): every
// place that showed NIFTY / BANKNIFTY lists every recorded index from the one list (lib/indices.js, generated from
// core/shared/contracts/kite_names.py), and an index with no data says "not recorded", never a 0. Old code: the strip,
// Home, the Charts rail, News, Ideas and System listed a hard-coded four (or two) and dropped SENSEX, BANKEX, NIFTY Next 50,
// NIFTY FPI 150 and SENSEX 50. Mocked bodies, fixed clock, no network, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/news', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams()}));

import {INDEX_LIST, NOT_RECORDED, everyIndex, indexRoot} from '../lib/indices.js';
import {indicesView} from '../components/shell/market-panel.js';
import {everyIndexRows} from '../components/dashboard/model.js';
import {indexPicks} from '../components/chart/rail-model.js';
import {parseChartLink} from '../components/chart/display.js';
import {kindCatalogue, kindSections, rowUnder, underChips} from '../components/desk/kinds.js';
import {IndexFilter} from '../components/ai/news/NewsBoard';
import {dataCollectionCard} from '../components/system/data-collection.js';
import IndexDatalist from '../components/trades/IndexDatalist.jsx';

const ROOTS = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50', 'SENSEX', 'BANKEX', 'NIFTYFPI', 'SENSEX50'];
const NOW = Date.parse('2026-11-16T11:00:00+05:30');
const at = new Date(NOW - 5000).toISOString();
// market-data's body: the option indices in `indices`, the other recorded ones in `other_indices` (only SENSEX priced)
const BODY = {indices: [{symbol: 'NIFTY', last: 25910.05, percent_change: 0.4, timestamp: at}, {symbol: 'BANKNIFTY', last: 58517.55, percent_change: -0.1, timestamp: at}],
  other_indices: [{symbol: 'SENSEX', name: 'SENSEX', last: 84562.78, percent_change: 0.3, timestamp: at}, {symbol: 'NIFTYFPI', name: 'NIFTY FPI 150', last: null, timestamp: ''}],
  vix: {current: 12.1, percent_change: 1.2}, orchestrator: {observed_at: at}};

describe('T-3660 the one index list', () => {
  it('is every recorded index of kite_names, in its order, with aliases resolved from the generated map', () => {
    expect(INDEX_LIST.map(i => i.symbol)).toEqual(ROOTS);
    expect(INDEX_LIST.filter(i => i.exchange === 'BSE').map(i => i.symbol)).toEqual(['SENSEX', 'BANKEX', 'SENSEX50']);
    expect([indexRoot('NIFTY 50'), indexRoot('BSE:SNSX50'), indexRoot('nifty fpi 150'), indexRoot('RELIANCE')]).toEqual(['NIFTY', 'SENSEX50', 'NIFTYFPI', null]);
    expect(everyIndex(BODY.indices, BODY.other_indices).map(x => [x.index.symbol, Boolean(x.row)])).toEqual(ROOTS.map(r => [r, ['NIFTY', 'BANKNIFTY', 'SENSEX', 'NIFTYFPI'].includes(r)]));
  });
});

describe('T-3660 every place lists every recorded index; no data = "not recorded", never a 0', () => {
  it('the ticker strip', () => {
    const v = indicesView({indices: BODY, context: {staleSeconds: 60}}, NOW, {id: 'SESSION'});
    const rows = v.rows.filter(r => r.symbol);
    expect(rows.map(r => r.symbol)).toEqual(ROOTS);
    expect(rows.find(r => r.symbol === 'SENSEX')).toMatchObject({last: '84,562.78', change: '▲ +0.30%'});
    for (const sym of ['FINNIFTY', 'NIFTYFPI', 'SENSEX50']) {
      const r = rows.find(x => x.symbol === sym);
      expect(r).toMatchObject({last: NOT_RECORDED, notRecorded: true});
      expect(`${r.last} ${r.change}`).not.toMatch(/\b0(\.0+)?\b|—/);
    }
  });

  it('Home: the Every index card', () => {
    const rows = everyIndexRows([...BODY.indices, ...BODY.other_indices]);
    expect(rows.map(r => r.symbol)).toEqual(ROOTS);
    expect(rows.find(r => r.symbol === 'SENSEX')).toMatchObject({recorded: true, value: '▲ +0.30%'});   // the price is the strip's
    expect(rows.find(r => r.symbol === 'NIFTYFPI')).toMatchObject({recorded: false, value: 'not recorded'});
    expect(rows.find(r => r.symbol === 'BANKEX').sentence).toBe('BANKEX: not recorded yet. The index feed has no price for it.');
  });

  it('Charts: the index picker and a /charts?symbol= link', () => {
    expect(indexPicks().map(p => p.symbol)).toEqual(ROOTS);
    expect(indexPicks().find(p => p.symbol === 'SENSEX50').label).toBe('SENSEX 50');
    expect(parseChartLink('?symbol=SENSEX')).toEqual({kind: 'index', symbol: 'SENSEX'});
    expect(parseChartLink('?symbol=NIFTYNXT50')).toEqual({kind: 'index', symbol: 'NIFTYNXT50'});
  });

  it('Ideas: Index options lists every index it covers and every index a row is about, counting its rows', () => {
    // owner 16 Nov 2026: the served covers (the lane's indices) first, then the recorded ones the rows name (not recorded)
    const cat = kindCatalogue({kinds: [{id: 'index_options', title: 'Index options', watches: '', covers: ROOTS.slice(0, 7), sides: []}]});
    const sections = [{id: 'watch', rows: [
      {key: 'level:NIFTY', group: 'index_level', label: 'NIFTY', band: 'watch'},
      {key: 'level:SENSEX', group: 'index_level', label: 'SENSEX', band: 'watch', status: 'Not recorded'},
      {key: 'level:SENSEX50', group: 'index_level', label: 'SENSEX50', band: 'watch', status: 'Not recorded'},
      {key: 'idea:1', group: 'index_option', label: 'Buy SENSEX 20 NOV 84500 CE', band: 'watch'},
      {key: 'idea:2', group: 'stock', label: 'Buy RELIANCE', band: 'watch'}]}];
    expect(rowUnder(sections[0].rows[3])).toBe('SENSEX');
    const chips = underChips(sections, cat, 'index_options');
    expect(chips.map(u => u.id)).toEqual([...ROOTS.slice(0, 7), 'SENSEX50']);
    expect(Object.fromEntries(chips.map(u => [u.id, u.n]))).toMatchObject({NIFTY: 1, SENSEX: 2, SENSEX50: 1, BANKEX: 0});
    expect(chips.find(u => u.id === 'SENSEX50').label).toBe('SENSEX 50');
    expect(kindSections(sections, 'index_options', 'all', 'SENSEX')[0].rows.map(r => r.key)).toEqual(['level:SENSEX', 'idea:1']);
    // under All the underlying choice filters nothing
    expect(kindSections(sections, 'all', 'all', 'SENSEX')[0].rows).toHaveLength(5);
  });

  it('News: the index filter links every index', () => {
    const html = renderToStaticMarkup(<IndexFilter focus="SENSEX" />);
    expect([...html.matchAll(/data-index="([A-Z0-9]+)"/g)].map(m => m[1])).toEqual(ROOTS);
    expect(html).toMatch(/href="\/news\?symbol=SENSEX50"/);
    expect(html.match(/aria-current="page"/g)).toHaveLength(1);
    expect(html).toMatch(/data-index="SENSEX" aria-current="page"/);
  });

  it('System: one data-collection row per recorded index, "Not recorded" in the service\'s words', () => {
    const view = {level: 'ok', datasets: [], index_rows: ROOTS.map(k => (k === 'NIFTY'
      ? {key: k, label: 'NIFTY 50', value: 'to Fri 13 Nov', level: 'info', text: 'NIFTY 50: ticks recorded for 20 sessions, newest Fri 13 Nov.'}
      : {key: k, label: k, value: 'Not recorded', level: 'watch', text: `${k}: not recorded (no ticks of it are stored yet).`}))};
    const card = dataCollectionCard(view);
    expect(card.indices.map(r => r.key)).toEqual(ROOTS);
    expect(card.indices.filter(r => r.value === 'Not recorded')).toHaveLength(ROOTS.length - 1);
  });

  it('Trades: the symbol pickers suggest every index', () => {
    const html = renderToStaticMarkup(<IndexDatalist />);
    expect([...html.matchAll(/value="([A-Z0-9]+)"/g)].map(m => m[1])).toEqual(ROOTS);
  });
});
