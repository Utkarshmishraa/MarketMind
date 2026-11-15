// T-2170 (owner 29 Oct: one scroll area per page, the shell's main content container; live check 07:15 on 32e4bf73):
// the Paper ledger body (/research?tab=paper) and the Charts stock search list (/charts) scrolled inside themselves.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { LAYOUT } from '../lib/ui-layout.js';
import { stockResultsView } from '../components/chart/stock-search.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const css = rel => readFileSync(path.resolve(here, rel), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
/** Every rule body whose last selector part is `cls` (all media blocks). */
const rules = (sheet, cls) => [...sheet.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  .filter(([, sel]) => sel.split(',').some(s => s.trim().split(/[\s>+~]+/).pop().replace(/:[\w-]+(\([^)]*\))?/g, '') === cls))
  .map(([, , body]) => body);
const INNER_SCROLL = /overflow(-y)?:\s*(auto|scroll)|(^|[;\s])(max-)?height:\s*(?!auto)/;

describe('T-2170: no inner scroll box on the Paper ledger or in the Charts stock search', () => {
  it('the Backtest screens body (Paper ledger) grows with its content: no overflow scroll, no fixed height', () => {
    const body = rules(css('../components/backtesting/BacktestScreens.module.css'), '.body');
    expect(body.length).toBeGreaterThan(0);
    for (const b of body) expect(b).not.toMatch(INNER_SCROLL);
  });
  it('the stock search list grows with its rows: no overflow scroll, no max-height', () => {
    const sheet = css('../components/chart/LiveChart.module.css');
    for (const cls of ['.stockResults', '.stockList']) for (const b of rules(sheet, cls)) expect(b).not.toMatch(INNER_SCROLL);
  });
  it('the short list size and the Show more step come from layout.json chartSearch', () => {
    expect(Number.isInteger(LAYOUT.chartSearch.shown) && LAYOUT.chartSearch.shown > 0).toBe(true);
    expect(Number.isInteger(LAYOUT.chartSearch.step) && LAYOUT.chartSearch.step > 0).toBe(true);
  });
  it('Show more adds one step at a time until every match is listed', () => {
    const rows = Array.from({length: 20}, (_, i) => ({symbol: `S${i}`}));
    const {shown, step} = LAYOUT.chartSearch;
    let n = shown, v = stockResultsView(rows, n, step);
    expect(v.visible).toHaveLength(Math.min(shown, rows.length));
    const seen = [v.visible.length];
    while (v.hidden > 0) {
      expect(v.next).toBe(Math.min(step, v.hidden));
      n += step; v = stockResultsView(rows, n, step); seen.push(v.visible.length);
    }
    expect(seen.at(-1)).toBe(rows.length);
    expect(v.next).toBe(0);
    expect(stockResultsView(rows.slice(0, 2), shown, step)).toEqual({visible: rows.slice(0, 2), hidden: 0, next: 0});
  });
});
