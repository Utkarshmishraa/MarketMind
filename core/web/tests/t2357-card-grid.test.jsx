// T-2357 (owner screenshot 30 Oct): the Dashboard's Market overview sat in a ~570 px column while its five columns were
// `repeat(5, minmax(0, 1fr))` and dropped to 3 / 2 only on SCREEN-width queries, so each column was ~100 px, the value
// beside "Leader" got ~10 px and `overflow-wrap: anywhere` broke "Services", "ADANIPORTS" one letter per line; the
// source line printed a raw NSE address. Fails on the old code: card grids follow the card's own width (the one
// fit-grid rule), text wraps between words, and a web-address source reads as words. Behaviour only, no pixels.
import {readFileSync, readdirSync, statSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {sourceWords} from '../lib/ui-core/fact-format.js';

const WEB = path.join(__dirname, '..');
const read = rel => readFileSync(path.join(WEB, rel), 'utf8');
const noComments = css => css.replace(/\/\*[\s\S]*?\*\//g, '');
function cssFiles(dir) {
  return readdirSync(path.join(WEB, dir)).flatMap(name => {
    const rel = `${dir}/${name}`;
    if (statSync(path.join(WEB, rel)).isDirectory()) return cssFiles(rel);
    return name.endsWith('.css') ? [rel] : [];
  });
}
const ALL_CSS = ['app', 'components', 'lib'].flatMap(cssFiles);
// T-2507: the Morning brief and Evening recap became the Dashboard's one phase card (Dashboard.module.css)
const CARD_MODULES = ['components/dashboard/Dashboard.module.css',
  'components/backtesting/BacktestScreens.module.css', 'components/chart/LiveChart.module.css',
  'components/market-insight/InsightScreen.module.css', 'components/development/architecture/ArchitectureView.module.css'];

describe('T-2357 card grids follow the card, not the screen', () => {
  it('one shared fit-grid rule: auto-fit columns of at least --card-min, never wider than the grid', () => {
    const rule = noComments(read('app/globals.css')).match(/\.fit-grid\s*\{([^}]*)\}/);
    expect(rule).not.toBeNull();
    expect(rule[1]).toMatch(/grid-template-columns:\s*repeat\(auto-fit,\s*minmax\(min\(var\(--card-min,\s*\d+px\),\s*100%\),\s*1fr\)\)/);
  });
  it('no card grid is a fixed repeat(N, minmax(0, 1fr)) (phone layouts, tables and the question rail are not card grids)', () => {
    const FIXED = /repeat\(\s*\d+\s*,\s*minmax\(\s*0/;
    for (const rel of CARD_MODULES.slice(1)) expect(noComments(read(rel)), rel).not.toMatch(/repeat\(\s*\d+\s*,\s*1fr|1fr 1fr;/);
    const rules = rel => [...noComments(read(rel)).matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, sel, body]) => [sel.trim(), body]);
    const cards = {'components/dashboard/Dashboard.module.css': ['.statTiles', '.idxTileSkeletonGroup', '.heatSkeleton'],
      'components/market-insight/InsightScreen.module.css': ['.band', '.facts'], 'components/chart/LiveChart.module.css': ['.kv'],
      // owner 8 Nov 2026: the Trades trade file's figures
      'components/trades/Trades.module.css': ['.factRows']};
    for (const [rel, sels] of Object.entries(cards)) {
      for (const [sel, body] of rules(rel)) if (sels.includes(sel)) expect(body, `${rel} ${sel}`).not.toMatch(FIXED);
    }
  });
  it('retires the unused legacy global card grids after caller search', () => {
    const css = noComments(read('app/globals.css'));
    for (const selector of ['.fno-analytics-grid', '.opportunity-board', '.opportunity-levels',
      '.opportunity-card .opportunity-levels',
      // T-2974 (T-2971 control-size audit): the v1 scan button, universe switcher and chips had no user left
      '.signal-scan-button', '.universe-switcher', '.dash-chip']) {
      expect(css, selector).not.toContain(selector);
    }
  });
  it('the facts lists use the shared rule (T-3380: on the drawn lists, not their JSX)', async () => {
    const {Facts} = await import('../components/market-insight/parts.jsx');
    const {HighLowCard} = await import('../components/chart/ChartCards.jsx');
    const facts = renderToStaticMarkup(<Facts items={[{label: 'PCR', value: '0.92'}, {label: 'Max pain', value: '25,000'}]} />);
    expect(facts).toMatch(/<dl class="[^"]*\bfit-grid\b[^"]*" data-testid="mi-facts">/);
    const highLow = renderToStaticMarkup(<HighLowCard facts={{high: 101, low: 99, range: 2}} timeframe="5minute" />);
    expect(highLow).toMatch(/<dl class="[^"]*\bfit-grid\b[^"]*">/);
  });
});

describe('T-2357 text wraps between words', () => {
  it('no stylesheet breaks inside words unless the line says why (a path, hash or command)', () => {
    for (const rel of ALL_CSS) {
      const text = read(rel);
      const lines = text.split('\n');
      // comments blanked (newlines kept), so a comment that only mentions the value never counts as a declaration
      text.replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' ')).split('\n').forEach((code, i) => {
        if (/overflow-wrap:\s*anywhere/.test(code)) expect(lines[i], `${rel}:${i + 1}`).toMatch(/\/\*\s*anywhere:/);
      });
    }
  });
});

describe('T-2381 symbol and contract names fit their card rows', () => {
  it('allows Desk and Trades grid children to shrink before the name wraps', () => {
    expect(noComments(read('components/trades/Trades.module.css'))).toMatch(/\.name\s*\{[^}]*min-width:\s*0\b/);
  });
});

describe('T-2357 a web-address source reads as words', () => {
  it('the NSE indices address is the NSE indices file; other addresses are their site', () => {
    expect(sourceWords('https://archives.nseindia.com/content/indices/csv')).toBe('NSE indices file');
    expect(sourceWords('https://archives.nseindia.com/content/indices/ind_nifty50list.csv')).toBe('NSE indices file');
    expect(sourceWords('https://www.example.org/data.csv')).toBe('example.org website');
  });
});
