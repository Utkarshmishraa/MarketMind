// T-2357 (owner screenshot 30 Oct): the Dashboard's Market overview sat in a ~570 px column while its five columns were
// `repeat(5, minmax(0, 1fr))` and dropped to 3 / 2 only on SCREEN-width queries, so each column was ~100 px, the value
// beside "Leader" got ~10 px and `overflow-wrap: anywhere` broke "Services", "ADANIPORTS" one letter per line; the
// source line printed a raw NSE address. Fails on the old code: card grids follow the card's own width (the one
// fit-grid rule), text wraps between words, and a web-address source reads as words. Behaviour only, no pixels.
import {readFileSync, readdirSync, statSync} from 'node:fs';
import path from 'node:path';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import MorningBrief, {factSourceText} from '../components/dashboard/MorningBrief.jsx';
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
const CARD_MODULES = ['components/dashboard/MorningBrief.module.css', 'components/dashboard/Dashboard.module.css',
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
    expect(noComments(read(CARD_MODULES[0])), CARD_MODULES[0]).not.toMatch(FIXED);
    for (const rel of CARD_MODULES.slice(2)) expect(noComments(read(rel)), rel).not.toMatch(/repeat\(\s*\d+\s*,\s*1fr|1fr 1fr;/);
    const rules = rel => [...noComments(read(rel)).matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, sel, body]) => [sel.trim(), body]);
    const cards = {'components/dashboard/Dashboard.module.css': ['.statTiles', '.idxTileSkeletonGroup', '.heatSkeleton'],
      'components/market-insight/InsightScreen.module.css': ['.band', '.facts'], 'components/chart/LiveChart.module.css': ['.kv']};
    for (const [rel, sels] of Object.entries(cards)) {
      for (const [sel, body] of rules(rel)) if (sels.includes(sel)) expect(body, `${rel} ${sel}`).not.toMatch(FIXED);
    }
  });
  it('retires the unused legacy global card grids after caller search', () => {
    const css = noComments(read('app/globals.css'));
    for (const selector of ['.fno-analytics-grid', '.opportunity-board', '.opportunity-levels',
      '.opportunity-card .opportunity-levels']) {
      expect(css, selector).not.toContain(selector);
    }
  });
  it('the Market overview columns, the recap metrics and the facts lists use the shared rule', () => {
    expect(read('components/dashboard/MorningBrief.jsx')).toMatch(/styles\.columns\} fit-grid/);
    expect(read('components/dashboard/EveningRecap.jsx')).toMatch(/styles\.recapMetrics\} fit-grid/);
    expect(read('components/desk/TodayPlanStrip.jsx')).toMatch(/styles\.recapMetrics\} fit-grid/);
    expect(read('components/market-insight/parts.jsx')).toMatch(/s\.facts\} fit-grid/);
    expect(read('components/BatchWorkspace.jsx')).toMatch(/styles\.stats\} fit-grid/);
    expect(read('components/WorkspaceOperations.module.css')).toMatch(/\.stats\s*\{[^}]*--card-min:\s*130px/);
    expect(read('components/WorkspaceOperations.module.css')).not.toMatch(/\.stats\s*\{[^}]*grid-template-columns/);
    expect(read('components/chart/LiveChartView.jsx')).not.toMatch(/className=\{styles\.kv\}/);
  });
  it('a name / value row lets the value drop under the name instead of shrinking it below a word', () => {
    const css = noComments(read('components/dashboard/MorningBrief.module.css'));
    expect(css).not.toMatch(/\.columns li\s*\{[^}]*grid-template-columns:\s*auto minmax\(0/);
    expect(css).toMatch(/\.columns li\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(css).toMatch(/\.columns li > strong\s*\{[^}]*min-width:\s*8ch/);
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
    expect(noComments(read('components/desk/Desk.module.css'))).toMatch(/\.rname\s*\{[^}]*min-width:\s*0\b/);
    expect(noComments(read('components/personal/PersonalTrades.module.css'))).toMatch(/\.lrow\s*>\s*\.lname\s*\{[^}]*min-width:\s*0\b/);
  });
});

describe('T-2357 a web-address source reads as words', () => {
  it('the NSE indices address is the NSE indices file; other addresses are their site', () => {
    expect(sourceWords('https://archives.nseindia.com/content/indices/csv')).toBe('NSE indices file');
    expect(sourceWords('https://archives.nseindia.com/content/indices/ind_nifty50list.csv')).toBe('NSE indices file');
    expect(sourceWords('https://www.example.org/data.csv')).toBe('example.org website');
    expect(factSourceText('https://archives.nseindia.com/content/indices/csv', null, false)).toBe('NSE indices file · time not recorded');
  });
  it('the Morning brief shows the name and keeps the address only in the tooltip', () => {
    const url = 'https://archives.nseindia.com/content/indices/ind_nifty50list.csv';
    const plan = {morning_brief: {bias: {value: 'TREND_UP', source: url, as_of: null},
      levels: null, india_vix: {value: null, reason: 'India VIX not available'}, pcr: {value: null},
      events: {items: [], source: 'Calendar', as_of: null}, fno_ban: {items: [], source: url, as_of: null},
      yesterday: {total_r: null, source: url, as_of: null}}};
    const html = renderToStaticMarkup(<MorningBrief plan={plan} leaders={[]} laggards={[]} movers={{rising: [], falling: []}} />);
    expect(html).toContain('NSE indices file');
    expect(html.replace(/title="[^"]*"/g, '')).not.toContain('nseindia.com');
  });
});

describe('T-2357 live 30 Oct: the Dashboard rows name their source in words', () => {
  it('a web-address universe source reads as the NSE indices file, never the address', async () => {
    const {buildView} = await import('../components/dashboard/Dashboard.jsx');
    const {configContext} = await import('./support/config-context.js');
    const now = new Date('2026-10-30T06:30:00+05:30');
    const {schedule, calendar, staleSeconds, rules} = configContext();
    const view = buildView({config: {schedule, calendar, staleSeconds, rules}, now, insight: {}, catalogue: {rows: []},
      universe: {source: 'https://archives.nseindia.com/content/indices/csv', rows: []},
      monitor: {data: null, error: ''}, plan: {data: null, error: ''}, news: {}, ui: {}});
    expect(view.dashboardSource).toBe('Dashboard company quotes · NSE indices file');
  });
});
