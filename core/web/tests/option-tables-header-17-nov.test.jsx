// Live check 17 Nov 2026 (click audit of the Option chain page): the Option tables header. Mocked data (the shared
// fixtures), fixed clock; behaviour and the presence of the selected look only, no layout values.
// T-3996: the chosen expiry chip had aria-pressed but the same face as every other chip (no selected style anywhere).
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {InsightScreenView} from '../components/market-insight/InsightScreen.jsx';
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
const tags = (h, attr) => [...h.matchAll(new RegExp(`<[^>]*${attr}="[^"]*"[^>]*>`, 'g'))].map(m => m[0]);

describe('Option tables header', () => {
  it('T-3996: the chosen expiry chip is marked selected and only it; the module gives the mark its own face', () => {
    const chips = tags(head(), 'data-expiry');
    expect(chips).toHaveLength(3);
    const marked = chips.filter(c => /data-pressed="yes"/.test(c));
    expect(marked).toHaveLength(1);
    expect(marked[0]).toMatch(/data-expiry="2026-10-13"/);
    expect(marked[0]).toMatch(/aria-pressed="true"/);
    const css = read('components/market-insight/InsightScreen.module.css');
    expect(css).toMatch(/\.tablesPicks > \[data-pressed='yes'\][^{]*\{[^}]*background:/);
    expect(read('components/market-insight/ResearchPage.module.css')).toMatch(/\.indexRow > \[data-pressed='yes'\][^{]*\{[^}]*background:/);
  });
});
