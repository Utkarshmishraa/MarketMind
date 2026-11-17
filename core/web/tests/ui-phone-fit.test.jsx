// T-3793 (live 17 Nov 2026 at 375 x 812 on build d1f2acbf): no page scrolled sideways, but on Option chain 392 elements of
// the Option tables section ran past the right edge (the section was a start-aligned flex item that took its content's
// 690 px; the pickers scrolled inside their row; the chain was its own wide table; the shared table's visually hidden
// header row still laid out 768 px wide), and on Home the index switcher (one sideways-scrolling row) and the "Next event"
// KPI value (nowrap) ran past it. Owner rule: nothing cut off, rows grow, no inner scroll bars.
//
// What this test can and cannot prove: jsdom and static markup have no layout, so it cannot measure a width. It checks the
// RULES that make a page fit a phone: (1) every table in the pages' main content is the shared DataTable with its phone
// mode (stacked rows, data-stack="phone"), never a page's own <table>; (2) the shared phone rules exist (stacked rows, no
// header row drawn, a wrapping KPI value); (3) the Option tables section and Home's switcher carry no sideways scroller
// or nowrap row and the section stretches to the page instead of taking its content's width. The proof that nothing runs
// past the edge is the live measurement at 375 px after the deploy (the lead's re-measure steps in the hand-back).
// Fails on the old code: the chain was a raw <table>, .tablesPicks / .indexBar scrolled sideways, the thead was laid out.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {InsightScreenView} from '../components/market-insight/InsightScreen.jsx';
import {GroupedChainTable, atmSignalIndex} from '../components/market-insight/OptionChainTab.jsx';
import DataTable, {groupRuns} from '../components/ui/DataTable';
import {QUESTION_IDS} from '../components/market-insight/model.js';
import * as F from './market-insight-fixtures.js';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const css = rel => fs.readFileSync(path.join(WEB, rel), 'utf8');
/** The body of the first rule whose selector is exactly `sel` (outside or inside a media block). */
const rule = (src, sel) => {
  const m = [...String(src).replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)].find(x => x[1].trim().split(/\s*,\s*/).includes(sel));
  return m ? m[2] : null;
};
/** The text of the phone media block(s) of a stylesheet (the one phone query of layout.json). */
const phoneBlocks = src => [...String(src).matchAll(/@media \(max-width: 599px\)[^{]*\{([\s\S]*?)\n\}/g)].map(m => m[1]).join('\n');

const noop = () => {};
const UI = {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false};
const optionChain = (q = 'q1') => renderWithQuery(<InsightScreenView symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q={q} strike={null}
  now={F.NOW} actions={new Proxy({}, {get: () => noop})} renderers={FIXTURE_RENDERERS} staleAfter={180} ui={UI} data={SCREEN_DATA} placed drawPending />);
const section = html => html.slice(html.indexOf('data-testid="option-tables-section"'));

describe('phone width: every table of the measured pages is the shared table with its phone rows', () => {
  it('the Option tables section has no table of its own: each one is the DataTable, stacked on a phone', () => {
    const h = section(optionChain());
    const tables = (h.match(/<table\b/g) || []).length;
    expect(tables).toBeGreaterThanOrEqual(3);   // the chain, the near-price matrix, where readings agree
    expect((h.match(/data-ui="data-table"[^>]*data-stack="phone"/g) || []).length).toBe(tables);
  });

  it('every question view of the Option chain page (its strike, build-up and rule tables) draws only the shared table', () => {
    for (const q of QUESTION_IDS) {
      const h = optionChain(q);
      const tables = (h.match(/<table\b/g) || []).length;
      expect((h.match(/data-ui="data-table"[^>]*data-stack="phone"/g) || []).length, q).toBe(tables);
    }
  });

  it('the chain is one grouped table, Calls | Strike | Puts, whose stacked cells say their side', () => {
    const c = F.CHAIN, rows = c.strikes.slice(2, 7);
    const h = renderWithQuery(<GroupedChainTable c={c} rows={rows} group="prices" sigs={atmSignalIndex(null, 'NIFTY')} inCorr={() => false} />);
    expect(h).toContain('data-ui="data-table"');
    expect(h).toContain('data-chain-scroll=""');
    expect(h).toMatch(/data-group-row[^>]*>.*Calls \(CE\).*Strike.*Puts \(PE\)/s);
    expect(h).toContain('data-label="Calls (CE) · Price"');
    expect(h).toContain('data-label="Puts (PE) · Model IV"');
    expect(h).toContain('data-label="Strike"');
    expect([...h.matchAll(/<tr[^>]*data-strike="(\d+)"/g)]).toHaveLength(5);
  });
});

describe('the shared table: column groups and the phone rows', () => {
  const columns = [{key: 'a', header: 'A'}, {key: 'b', header: 'B'}, {key: 'k', header: 'Strike'}, {key: 'c', header: 'C'}];
  it('groups become one header cell per run of columns; a column in no group gets an empty cell', () => {
    const groups = [{label: 'Calls', keys: ['a', 'b']}, {label: 'Puts', keys: ['c']}];
    expect(groupRuns(columns, groups)).toEqual([{label: 'Calls', span: 2}, {label: '', span: 1}, {label: 'Puts', span: 1}]);
    expect(groupRuns(columns, groups, 1)).toEqual([{label: '', span: 1}, {label: 'Calls', span: 2}, {label: '', span: 1}, {label: 'Puts', span: 1}]);
  });

  it('each cell keeps its value in one block (a stacked row is label | value, never a cell split over the grid)', () => {
    const h = renderWithQuery(<DataTable label="t" columns={columns} rows={[{a: 1, b: 2, k: 3, c: 4}]} rowKey={() => 'r'}
      groups={[{label: 'Calls', keys: ['a', 'b']}]} rowAttrs={() => ({'data-strike': '3'})} />);
    expect(h).toMatch(/<td[^>]*data-label="Calls · A"><div class="[^"]*cellValue[^"]*">1<\/div><\/td>/);
    expect(h).toMatch(/<tr[^>]*data-strike="3"/);
    expect(h).toContain('scope="colgroup"');
  });
});

describe('phone width: the stylesheet rules that keep everything on the screen', () => {
  it('the shared table stacks its rows on a phone and draws no header row there', () => {
    const phone = phoneBlocks(css('components/ui/ui.module.css'));
    expect(phone).toMatch(/\.tableWrap\[data-stack='phone'\] thead \{ display: none; \}/);
    expect(phone).toMatch(/\.tableWrap\[data-stack='phone'\] td \{ display: grid;/);
    expect(phone).toMatch(/\.tableWrap\[data-stack='phone'\] \{ overflow-x: visible; \}/);
  });

  it('the Option tables section stretches to the page, its pickers wrap, nothing scrolls sideways inside it', () => {
    const src = css('components/market-insight/InsightScreen.module.css');
    expect(rule(src, '.tablesSection')).toMatch(/align-self: stretch/);
    expect(rule(src, '.tablesSection')).toMatch(/max-width: calc\(100% - 2 \* var\(--pad\)\)/);
    expect(rule(src, '.tablesPicks')).toMatch(/flex-wrap: wrap/);
    for (const sel of ['.tablesSection', '.tablesHead', '.tablesPicks', '.tablesPart', '.tablesBody']) {
      expect(rule(src, sel), sel).not.toMatch(/overflow(-x)?:\s*(auto|scroll)|white-space:\s*nowrap|flex-wrap:\s*nowrap/);
    }
    expect(phoneBlocks(src)).toMatch(/\.tablesPart \[data-chain-scroll\] \{ max-height: none; overflow: visible; \}/);
  });

  it('Home: the index switcher wraps (no sideways row) and a long KPI value wraps inside its tile', () => {
    const home = css('components/dashboard/Dashboard.module.css');
    expect(home).not.toMatch(/\.indexBar[^{]*\{[^}]*(overflow-x|nowrap)/);
    expect(rule(css('lib/ui-core/ui.css'), '.ui-choices')).toMatch(/flex-wrap: wrap/);
    const ui = css('lib/ui-core/ui.css');
    const medium = ui.slice(ui.indexOf('@media (max-width: 1023px) {'));
    expect(medium.slice(0, medium.indexOf('\n}'))).toMatch(/\.ui-kpi-value \{ flex: 0 1 auto; min-width: 0; white-space: normal;/);
  });

  it('the Option chain button rows never grow past their panel', () => {
    expect(rule(css('components/market-insight/MarketInsight.module.css'), '.btnGroup')).toMatch(/max-width: 100%/);
  });
});
