// Live check 17 Nov 2026 (click audit of the Option chain page): the Option tables header. Mocked data (the shared
// fixtures), fixed clock; behaviour and the presence of the selected look only, no layout values.
// T-3996: the chosen expiry chip had aria-pressed but the same face as every other chip (no selected style anywhere).
// T-3995: the top index row named 9 indices, the Option tables row 7 (it dropped the ones without recorded option data).
// T-4003: at 390 px the sticky header (9 index and 8 expiry chips) took about a third of the screen.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {InsightScreenView} from '../components/market-insight/InsightScreen.jsx';
import {IndexRow} from '../components/market-insight/ResearchPage.jsx';
import {INDEX_LIST} from '../lib/indices';
import * as F from './market-insight-fixtures.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = rel => readFileSync(path.resolve(here, '..', rel), 'utf8');
const noop = () => {};
const UI = {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false};
const CATALOGUE = {symbols: {NIFTY: {state: 'FRESH', lot_size: 65, expiries: ['2026-10-13', '2026-10-20', '2026-10-27']}}};
const DATA = {...SCREEN_DATA, catalogue: F.q(CATALOGUE)};
const props = (over = {}) => ({symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
  now: F.NOW, renderers: FIXTURE_RENDERERS, staleAfter: F.CONTEXT_CONFIG.stale_after_seconds, ui: UI, data: DATA, placed: true,
  actions: new Proxy({}, {get: () => noop}), ...over});
const head = (over = {}) => {
  const page = renderWithQuery(<InsightScreenView {...props(over)} />);
  const at = page.indexOf('data-tables-head');
  return page.slice(at, page.indexOf('</header>', at));
};
// the shared list as config/context serves it: two indices without recorded option data
const INDICES = INDEX_LIST.map(i => ({symbol: i.symbol, label: i.label, exchange: i.exchange, recorded: !['NIFTYNXT50', 'SENSEX50'].includes(i.symbol)}));
const tags = (h, attr) => [...h.matchAll(new RegExp(`<[^>]*${attr}="[^"]*"[^>]*>`, 'g'))].map(m => m[0]);

describe('Option tables header', () => {
  it('T-3996: the chosen expiry chip is marked selected and only it; the shared pressed look gives the mark its face (T-4140)', () => {
    const chips = tags(head(), 'data-expiry');
    expect(chips).toHaveLength(3);
    const marked = chips.filter(c => /data-pressed="yes"/.test(c));
    expect(marked).toHaveLength(1);
    expect(marked[0]).toMatch(/data-expiry="2026-10-13"/);
    expect(marked[0]).toMatch(/aria-pressed="true"/);
    expect(marked[0]).toMatch(/class="ui-btn"/);
    // T-4140: the face is the shared button's one pressed rule; the pickers keep no copy of it
    expect(read('lib/ui-core/ui.css')).toMatch(/\.ui-btn\[data-pressed='yes'\][^{]*\{[^}]*background:/);
    for (const own of ['components/market-insight/InsightScreen.module.css', 'components/market-insight/ResearchPage.module.css']) expect(read(own), own).not.toMatch(/data-pressed|Picks > \[aria-pressed/);
  });

  it('T-3995: the Option tables row lists every index of the one list, as the top row does; unrecorded ones disabled and labelled', () => {
    const top = renderWithQuery(<IndexRow subject={{symbol: 'NIFTY', label: 'NIFTY 50'}} indices={INDICES} />);
    const order = h => tags(h, 'data-index').map(c => c.match(/data-index="([^"]+)"/)[1]);
    const row = head({indices: INDICES});
    expect(order(row)).toEqual(order(top));
    expect(order(row)).toEqual(INDICES.map(i => i.symbol));
    const off = tags(row, 'data-index').filter(c => /data-recorded="no"/.test(c));
    expect(off.map(c => c.match(/data-index="([^"]+)"/)[1])).toEqual(['NIFTYNXT50', 'SENSEX50']);
    for (const c of off) expect(c).toMatch(/disabled/);
    expect(row).toMatch(/not recorded<\/button>/);
  });

  it('T-4003: the header stays in view on a wide screen but never on a phone (it held a third of a 390 px screen)', () => {
    const css = read('components/market-insight/InsightScreen.module.css');
    expect(css).toMatch(/\n\.tablesHead \{[^}]*position: sticky/);
    const phone = css.slice(css.lastIndexOf('@media (max-width: 599px)'));
    expect(phone).toMatch(/^@media \(max-width: 599px\)[^{]*\{[\s\S]*?\.tablesHead \{[^}]*position: static[\s\S]*?\n\}/);
  });
});
