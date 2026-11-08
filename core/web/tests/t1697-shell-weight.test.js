// T-1697 (live 24 Oct: every page paid ~260-280 KB for the shared shell before its own code): what the shell loads on
// EVERY page. Fails on the old app: (1) the shell's static imports reached the Charts view model and the candle-history
// rules (components/chart/model.js, lib/chart-history.js through quick-view-model.js; ~14 KB gzip on every page) only to
// clean a contract for <ContractLink>; (2) the System pill read the whole operations board (~57 KB, 10 KB gzip) every 15 s
// for three facts. No network: fetch is mocked; SIMULATED board.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {GET} from '../app/api/shell/health/route.js';
import {OPS_BOARD_SCHEMA, SHELL_HEALTH_SCHEMA, shellHealth, shellHealthOf} from '../lib/shell-health';
import {BOARD_AI_ON} from './e2e/support/ops-board-fixture';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const EXTS = ['', '.js', '.jsx', '.ts', '.tsx', '.cjs', '/index.js', '/index.ts'];

function resolve(from, spec) {
  const base = spec.startsWith('@/') ? path.join(WEB, spec.slice(2)) : spec.startsWith('.') ? path.resolve(path.dirname(from), spec) : null;
  if (!base) return null;   // a package
  for (const ext of EXTS) { const f = base + ext; if (fs.existsSync(f) && fs.statSync(f).isFile()) return f; }
  return null;
}

/** Every file the entry's STATIC imports reach (import ... from, export ... from, require; never `import()` or types). */
function staticClosure(entry) {
  const seen = new Set();
  const todo = [path.join(WEB, entry)];
  while (todo.length) {
    const file = todo.pop();
    if (seen.has(file) || !/\.(m?[jt]sx?|cjs)$/.test(file)) continue;
    seen.add(file);
    const src = fs.readFileSync(file, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
    const specs = [...src.matchAll(/^\s*(?:import|export)\s+(?!type\b)(?:[^'";]*?\sfrom\s+)?['"]([^'"]+)['"]/gm),
      ...src.matchAll(/\brequire\(\s*['"]([^'"]+)['"]\s*\)/g)].map(m => m[1]);
    for (const spec of specs) { const f = resolve(file, spec); if (f) todo.push(f); }
  }
  return [...seen].map(f => path.relative(WEB, f).split(path.sep).join('/'));
}

afterEach(() => vi.unstubAllGlobals());

describe('T-1697 the shell loads only what every page needs', () => {
  it('the layout reaches neither the Charts model, the candle-history rules nor the full board hook', () => {
    const closure = staticClosure('app/layout.jsx');
    expect(closure).toContain('components/shell/Shell.jsx');
    expect(closure).toContain('components/chart/quick-contract.js');   // the light contract rule <ContractLink> needs
    for (const heavy of ['components/chart/model.js', 'lib/chart-history.js', 'components/chart/quick-view-model.js',
      'hooks/useOpsBoard.ts']) expect(closure, heavy).not.toContain(heavy);
  });

  // T-1724: the alert code the shell downloads after the first paint (alerts-fx.js through LiveAlerts) and the test-mode
  // hook of Trades / Options reached the whole Desk formatting file (desk-format.js, ~45 KB) for price, hhmm and testGate;
  // they read the small fmt-core.js now. Old code: both closures held desk-format.js.
  it('the alert code and the test-mode hook do not pull the Desk formatting file', () => {
    for (const entry of ['components/alerts-global/LiveAlerts.jsx', 'hooks/useTestMode.js']) {
      const closure = staticClosure(entry);
      expect(closure, entry).toContain('lib/desk-logic/fmt-core.js');
      expect(closure, entry).not.toContain('lib/desk-logic/desk-format.js');
    }
    expect(staticClosure('components/alerts-global/GlobalAlerts.jsx')).not.toContain('lib/desk-logic/alerts-fx.js');
  });

  it('desk-format re-exports the fmt-core helpers (one copy, the same answers)', async () => {
    const core = (await import('../lib/desk-logic/fmt-core.js')).default;
    const fmt = (await import('../lib/desk-logic/desk-format.js')).default;
    const src = fs.readFileSync(path.join(WEB, 'lib/desk-logic/desk-format.js'), 'utf8');
    expect(src).not.toMatch(/const (num|dateOf|price|hhmm) = |function testGate|NF_PRICE|DT_HHMM/);   // no second copy
    for (const k of ['TEST_LABEL', 'TEST_TITLE']) expect(fmt[k], k).toBe(core[k]);
    for (const v of [1234.5, -0.05, NaN, null]) expect(fmt.price(v)).toBe(core.price(v));
    // the clock comes from desk-format-core (it reads lib/ist-format.js istClock): one function, one answer
    const deskCore = (await import('../lib/desk-logic/desk-format-core.js')).default;
    expect(fmt.istClock('2026-10-24T04:05:00Z')).toBe(deskCore.istClock('2026-10-24T04:05:00Z'));
    expect(deskCore.istClock('2026-10-24T04:05:00Z')).toBe('09:35');
    expect(fmt.testGate({available: true})).toEqual(core.testGate({available: true}));
    expect(core.price(1234.5)).toBe('1,234.50');
    expect(core.testGate(null)).toMatchObject({available: false, label: 'TEST / HISTORICAL REPLAY'});
  });

  // T-1697 (live 29 Oct 10:48, first 10 s: Dashboard 333, Trades 441, Backtest 419 KB vs 330; Backtest 297 on 26 Oct).
  // Old code: Trades downloaded the Desk's row model (desk-rows + desk-format, one 37 KB gzip chunk) for the one-line
  // "your own position" alert rule and the Charts model (+ candle-history rules) for the index list; the Dashboard
  // downloaded the whole Trades model (~20 KB gzip source) for the "Not available" words; Backtest's server page called
  // next/dynamic, which did not split its client tabs, so Idea families downloaded Alert review's Desk logic.
  it('Trades and the Dashboard read small shared rules, not another page\'s model', () => {
    const trades = staticClosure('app/personal-trades/page.jsx');
    expect(trades).toContain('lib/personal-alert.js');
    expect(trades).toContain('lib/missing-words.js');
    for (const heavy of ['lib/desk-logic/desk-rows.js', 'lib/desk-logic/desk-format.js', 'components/chart/model.js', 'lib/chart-history.js']) {
      expect(trades, heavy).not.toContain(heavy);
    }
    const dashboard = staticClosure('app/dashboard/page.jsx');
    expect(dashboard).toContain('lib/missing-words.js');
    expect(dashboard).not.toContain('components/personal/model.js');
  });

  it('Backtest\'s other tabs are split in a client module; its server page calls no next/dynamic', () => {
    const page = fs.readFileSync(path.join(WEB, 'app/backtesting/page.jsx'), 'utf8');
    expect(page).not.toMatch(/from 'next\/dynamic'/);
    // T-3273: the rebuilt page's container loads every tab but Families as its own chunk
    const tabs = fs.readFileSync(path.join(WEB, 'components/backtesting/BacktestPage.jsx'), 'utf8');
    expect(tabs.startsWith("'use client';")).toBe(true);
    for (const tab of ['MyStrategiesTab', 'ResearchRulesTab', 'BacktestTestDayRuns', 'SetupTest']) expect(tabs).toMatch(new RegExp(`import\\('[./]+${tab}'\\)`));
    const closure = staticClosure('app/backtesting/page.jsx');
    for (const lazy of ['components/backtesting/BacktestTestDayRuns.jsx', 'components/backtesting/MyStrategiesTab.jsx', 'components/backtesting/DetailsDrawer.jsx',
      'components/desk/desk-core.js']) expect(closure, lazy).not.toContain(lazy);
  });

  it("the production build keeps each page's CSS modules to that page (no cross-page CSS chunking)", async () => {
    const {default: nextConfig} = await import('../next.config.js');
    class CssChunkingPlugin {}
    class OtherPlugin {}
    const build = nextConfig.webpack({plugins: [new CssChunkingPlugin(), new OtherPlugin()], module: {}}, {dev: false});
    expect(build.plugins.map(p => p.constructor.name)).toEqual(['OtherPlugin']);
  });

  // T-2507 / T-2509 W: the Ready and Data chips read the lean view: the board's two server-built header facts
  // (header.readiness, header.data) and computed at; nothing else of the board (old code: overall, causes, incidents and
  // the capture cards, from which the web computed its own answers)
  it('the header chips read a lean view of the board: header.readiness, header.data, computed at', () => {
    const lean = shellHealth(BOARD_AI_ON);
    expect(lean).toEqual({schema: SHELL_HEALTH_SCHEMA, computed_at: BOARD_AI_ON.computed_at,
      header: {readiness: BOARD_AI_ON.header.readiness, data: BOARD_AI_ON.header.data}});
    expect(shellHealth({...BOARD_AI_ON, header: {overall: 'OK'}}).header).toEqual({});   // an older board: no blocks, never "OK"
    expect(JSON.stringify(lean).length).toBeLessThan(Math.min(2048, JSON.stringify(BOARD_AI_ON).length / 5));   // six short items
    expect(shellHealth({...BOARD_AI_ON, schema: 'something.else'})).toBeNull();   // never "OK" from an unknown body
    expect(shellHealthOf(BOARD_AI_ON)).toBeNull();   // the full board is not the pill's answer
    expect(shellHealthOf(lean)).toBe(lean);
    expect(BOARD_AI_ON.schema).toBe(OPS_BOARD_SCHEMA);
  });

  it('GET /api/shell/health answers the lean view; 503 + Retry-After while decisions is down; no "OK" from a wrong body', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(BOARD_AI_ON), {status: 200, headers: {'content-type': 'application/json'}}));
    vi.stubGlobal('fetch', fetchMock);
    let res = await GET();
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual(shellHealth(BOARD_AI_ON));
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/api\/ideas\/operations\/board$/);
    vi.stubGlobal('fetch', vi.fn(async () => { throw Object.assign(new TypeError('fetch failed'), {cause: {code: 'ECONNREFUSED'}}); }));
    res = await GET();
    expect(res.status).toBe(503);
    expect(res.headers.get('retry-after')).toBe('5');
    expect((await res.json()).detail).toMatch(/^The ideas service is not answering/);
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({schema: 'x'}), {status: 200})));
    expect((await GET()).status).toBe(502);
  });
});

// T-2524 (next build 31 Oct: the shell every page loads first was 186.5 KB gzip, budget 230; the Desk's code one ~216 KB
// chunk). Old code fails each check: the shell's static imports reached the Ask panel and its model (with the fact
// formats and the plain-words map), the Market panel's details (teaching texts, WS words), the ? menu's plain-words
// version line and the tour; the Desk page reached no read table, so its reads waited for the Desk's whole chunk.
describe('T-2524 what the shell and the Desk page load first', () => {
  it('the shell entry reaches none of the parts that load on first use', () => {
    const closure = staticClosure('app/layout.jsx');
    for (const light of ['components/ask/AskLauncher.jsx', 'components/shell/MarketPanel.jsx', 'components/shell/StatusChips.jsx', 'components/shell/learn.js',
      'components/alerts-global/GlobalAlerts.jsx']) expect(closure, light).toContain(light);
    for (const heavy of ['components/ask/AskMarketMind.jsx', 'lib/ask-marketmind.js', 'lib/ui-core/fact-format.js',
      'lib/ui-core/plain-words.js', 'components/shell/MarketWhy.jsx', 'components/shell/ws-view.js', 'components/shell/teaching.js',
      'components/shell/HelpMenuBody.jsx', 'components/shell/ShellTour.jsx',
      // the alerts rail: its box, hook and rules load after the first paint (T-1655)
      'components/alerts-global/LiveAlerts.jsx', 'components/alerts-global/AlertBox.jsx', 'components/alerts-global/useGlobalAlerts.js',
    ]) expect(closure, heavy).not.toContain(heavy);
  });

  it('each lazy part is loaded by import() from the shell part that shows it', () => {
    const src = f => fs.readFileSync(path.join(WEB, f), 'utf8');
    expect(src('components/ask/AskLauncher.jsx')).toMatch(/import\('\.\/AskMarketMind'\)/);
    expect(src('components/shell/StatusChips.jsx')).toMatch(/lazy\(\(\) => import\('\.\/MarketWhy'\)\)/);   // owner 4 Nov: the chips' details
    expect(src('components/shell/Strip.jsx')).toMatch(/lazy\(\(\) => import\('\.\/HelpMenuBody'\)\)/);
    expect(src('components/shell/Shell.jsx')).toMatch(/lazy\(\(\) => import\('\.\/ShellTour'\)\)/);
  });

  it("the Desk page reaches the Desk's read table, not the Desk's code", async () => {
    const closure = staticClosure('app/orchestrator/page.jsx');
    expect(closure).toContain('components/desk/desk-reads.js');
    expect(closure).toContain('lib/desk-logic/desk-sources.js');
    for (const heavy of ['components/desk/DeskApp.jsx', 'components/desk/desk-core.js', 'lib/desk-logic/desk-model.js',
      'lib/desk-logic/desk-format.js']) expect(closure, heavy).not.toContain(heavy);
    // one table: the Desk's model no longer carries its own copy
    const M = (await import('../lib/desk-logic/desk-model.js')).default;
    expect(M.SOURCES).toBeUndefined();
    expect(M.API_BASE).toBeUndefined();
  });
});
