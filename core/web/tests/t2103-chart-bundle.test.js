// T-2103 (Codex probe 28 Oct: /chart moved 361 KB of JavaScript, budget 230): what the Charts page ships first.
// Old behaviour these tests fail on: LiveChart and CandlesChart loaded the chart library as a namespace
// (`mod = await import('lightweight-charts')`), which marks every export used, so the build shipped the whole library
// (yield-curve and options charts, area / bar / baseline series, watermarks) to draw candles, lines and histograms.
import {readFileSync, readdirSync, statSync, existsSync} from 'node:fs';
import {dirname, join, relative} from 'node:path';
import {describe, expect, it, vi} from 'vitest';

vi.mock('lightweight-charts', () => ({
  createChart: () => 'chart', createSeriesMarkers: () => 'markers', CandlestickSeries: {k: 'candle'}, HistogramSeries: {k: 'hist'},
  LineSeries: {k: 'line'}, AreaSeries: {k: 'area'}, createOptionsChart: () => 'options',
}));

const WEB = join(__dirname, '..');
const LOADER = join(WEB, 'lib', 'chart-library.js');
const read = f => readFileSync(f, 'utf8');
const withoutComments = src => src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');

function sourceFiles(dir) {
  return readdirSync(dir).flatMap(name => {
    const f = join(dir, name);
    if (statSync(f).isDirectory()) return name === 'node_modules' || name === 'tests' || name.startsWith('.') ? [] : sourceFiles(f);
    return /\.(jsx?|tsx?|cjs|mjs)$/.test(name) ? [f] : [];
  });
}
const APP_SOURCES = ['app', 'components', 'hooks', 'lib'].flatMap(d => sourceFiles(join(WEB, d)));

// the static (first-bundle) import graph of one entry: `import ... from`, `export ... from` and `require(...)`, never
// `import(...)` / React.lazy / next/dynamic (those load after mount, in their own chunk)
const EXT = ['', '.js', '.jsx', '.ts', '.tsx', '.cjs', '/index.ts', '/index.js', '/index.jsx', '/index.tsx'];
const STATIC = /(?:^|\n)\s*(?:import|export)\s(?:[^'"()]*?\sfrom\s*)?['"]([^'"]+)['"]|\brequire\(\s*['"]([^'"]+)['"]\s*\)/g;
function resolve(from, spec) {
  if (!spec.startsWith('.') && !spec.startsWith('@/')) return `npm:${spec}`;
  const base = spec.startsWith('@/') ? join(WEB, spec.slice(2)) : join(dirname(from), spec);
  const hit = EXT.map(e => base + e).find(p => existsSync(p) && statSync(p).isFile());
  return hit || null;
}
function staticGraph(entry) {
  const seen = new Set(), todo = [entry];
  while (todo.length) {
    const f = todo.pop();
    if (seen.has(f)) continue;
    seen.add(f);
    if (f.startsWith('npm:') || /\.(css|json)$/.test(f)) continue;
    for (const m of withoutComments(read(f)).matchAll(STATIC)) {
      const r = resolve(f, m[1] || m[2]);
      if (r) todo.push(r);
    }
  }
  return [...seen].map(f => (f.startsWith('npm:') ? f : relative(WEB, f).replace(/\\/g, '/')));
}

describe('T-2103 the Charts page first bundle', () => {
  it('the chart library and the panels not shown by default stay out of the page first bundle', () => {
    const graph = staticGraph(join(WEB, 'app', 'chart', 'page.jsx'));
    expect(graph).toContain('components/chart/ChartsPage.jsx');           // the walker follows the page
    expect(graph).toContain('lib/chart-library.js');
    expect(graph).not.toContain('npm:lightweight-charts');                 // loaded after mount, through the loader
    expect(graph).not.toContain('components/chart/OptionAlertWorkspace.jsx');   // the folded option-alert workspace
    expect(graph).not.toContain('components/chart/ContractQuickView.jsx');      // the quick view opens on a click
  });

  // T-2288: the Charts list runs the Desk's row model (desk-rows.js), which required the whole Desk formatting file
  // (desk-format.js: plain-words layer, copy helper, backtest stats, AI chip, served-session walk) for ~25 helpers, so
  // /chart shipped all 66 exports in one chunk. Old code: the page graph reached desk-format.js.
  it('the Charts list reads the small desk-format-core.js, never the whole Desk formatting file', async () => {
    const graph = staticGraph(join(WEB, 'app', 'chart', 'page.jsx'));
    expect(graph).toContain('lib/desk-logic/desk-rows.js');
    expect(graph).toContain('lib/desk-logic/desk-format-core.js');
    expect(graph).not.toContain('lib/desk-logic/desk-format.js');
    // one source: desk-format re-exports the moved helpers (the same answers) and defines none of them again
    const core = (await import('../lib/desk-logic/desk-format-core.js')).default;
    const fmt = (await import('../lib/desk-logic/desk-format.js')).default;
    // T-2507 wave 1: money and signedMoney left both files for lib/ui-core/money.js (one rupee format)
    for (const k of ['istDay', 'stampAt', 'queueKind', 'gateVerdict', 'approveBlockReason', 'sideLabel', 'tradeSide', 'reviewLines', 'leftText', 'staleAge']) {
      expect(typeof fmt[k], k).toBe('function');
    }
    expect(fmt.money).toBeUndefined(); expect(core.signedMoney).toBeUndefined();
    expect(fmt.stampAt('2026-10-24T04:05:00Z', Date.parse('2026-10-25T04:00:00Z'))).toBe('24 Oct 09:35');
    expect(core.sideLabel({option: true, optionType: 'PE'})).toBe(fmt.sideLabel({option: true, optionType: 'PE'}));
    expect(fmt.gateVerdict({verdict: 'PASS', checks: [{status: 'UNAVAILABLE'}]}).text).toBe('UNAVAILABLE');
    expect(withoutComments(read(join(WEB, 'lib', 'desk-logic', 'desk-format.js')))).not.toMatch(/NF_MONEY|NF_WHOLE|DT_DAY|function (gateVerdict|tradeSide|sideLabel|reviewLines)|const (money|istDay|stampAt|queueKind) = /);
    expect('AI_CHIP' in core).toBe(false);
  });

  // T-2103 (next build 31 Oct): the option-chain overlay's read definitions (hooks/useMarketInsight with the Options
  // page's model, labels and relay, ~55 KB of source) shipped with every Charts load though every Option chain switch
  // starts off. Old code: the page graph reached hooks/useMarketInsight.ts and components/market-insight/model.js.
  it('the option-chain read code is not on the page: the OI figures come in the one chart view', () => {
    const graph = staticGraph(join(WEB, 'app', 'chart', 'page.jsx'));
    expect(graph).toContain('components/chart/oi-levels.js');             // the switches and their words stay
    expect(graph).not.toContain('hooks/useMarketInsight.ts');
    expect(graph).not.toContain('components/market-insight/model.js');
    expect(graph).not.toContain('components/market-insight/lib/api.js');
    expect(withoutComments(read(join(WEB, 'components', 'chart', 'ChartsPage.jsx')))).not.toContain('useMarketInsight');
  });

  it('one loader: no namespace or dynamic import of the chart library anywhere else', () => {
    const offenders = APP_SOURCES.filter(f => f !== LOADER).filter(f => {
      const src = withoutComments(read(f));
      return /import\s*\(\s*(?:\/\*[\s\S]*?\*\/\s*)?['"]lightweight-charts['"]/.test(src) || /import\s+\*\s+as\s+\w+\s+from\s+['"]lightweight-charts['"]/.test(src);
    }).map(f => relative(WEB, f));
    expect(offenders).toEqual([]);
  });

  it('the loader names only the library parts MIA draws with, and every part a chart uses is named', async () => {
    const {CHART_LIBRARY_EXPORTS, loadChartLibrary} = await import('../lib/chart-library.js');
    const comment = read(LOADER).match(/webpackExports:\s*\[([^\]]*)\]/);
    expect(comment, 'webpackExports magic comment').toBeTruthy();
    expect(JSON.parse(`[${comment[1]}]`)).toEqual([...CHART_LIBRARY_EXPORTS]);
    // a part a chart reads from the loaded library but the loader does not name would be undefined in the build
    const used = new Set();
    for (const f of ['components/chart/use-chart-canvas.js', 'components/market-insight/CandlesChart.jsx']) {
      const src = read(join(WEB, f));
      for (const m of src.matchAll(/\bmod\.([A-Za-z]\w*)/g)) used.add(m[1]);
      for (const m of src.matchAll(/const\s*\{([^}]*)\}\s*=\s*mod\b/g)) m[1].split(',').map(x => x.trim()).filter(Boolean).forEach(x => used.add(x));
    }
    expect(used.size).toBeGreaterThanOrEqual(4);
    expect([...used].filter(x => !CHART_LIBRARY_EXPORTS.includes(x))).toEqual([]);
    const lib = await loadChartLibrary();
    for (const name of CHART_LIBRARY_EXPORTS) expect(lib[name], name).toBeTruthy();
  });
});
