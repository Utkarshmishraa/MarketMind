// T-4003, Charts part (click audit 17 Nov 2026 at 390 px; measured again live 19 Nov on build 66cda2d3).
// Reported: 'Most put positions' and 'Most call positions' end at 402 px on a 386 px screen. Measured: two faults.
// 1. Those names are the bold labels of the Help lines under the chart. The closed Help is a box as narrow as the word
//    'Help' and its lines stayed laid out inside it, so each label stuck 16 px out of the screen: unseen, but measured.
// 2. Seen: an open switch menu (Lines / Indicators / Options lines) hung from its own head's left edge at up to 90 % of
//    the screen's width, so the Indicators menu ended at 441 px and the Options lines menu at 548 px of 390 (cut off).
// Root cause of 2: the open menu's positioned ancestor was its own head (wherever in the row that stood), not the bar.
// What this cannot prove: static markup has no layout, so no width is measured here. It checks the RULES that keep the
// menus inside a narrow screen (the lead's live re-measure at 390 px is the proof). Fails on the old stylesheet.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {Toolbar} from '../components/chart/ChartToolbar';
import {toolbarButtons} from '../components/chart/toolbar-model';
import {CHART_INDICATORS_DEFAULT} from '../components/chart/catalogue';
import {LEVEL_GROUPS_DEFAULT} from '../lib/chart-history';
import {SHOW_DEFAULT} from '../components/chart/display';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CSS = fs.readFileSync(path.join(WEB, 'components/chart/LiveChart.module.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
/** The rules of the stylesheet's narrow-screen blocks (one column: the phone and a narrow window), as [selector, body]. */
const narrowRules = [...CSS.matchAll(/@media \(max-width: 760px\)\s*\{([\s\S]*?)\n\}/g)].flatMap(m => [...m[1].matchAll(/([^{}]+)\{([^{}]*)\}/g)])
  .map(m => [m[1].trim(), m[2]]);
const narrow = sel => narrowRules.filter(([s]) => s.split(/\s*,\s*/).includes(sel)).map(([, body]) => body).join(';');
const rule = sel => [...CSS.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(m => m[1].trim().split(/\s*,\s*/).includes(sel)).map(m => m[2]).join(';');

describe('T-4003 Charts on a phone: the switch menus stay inside the screen', () => {
  it('every switch menu is a child of the one bar, and its switches wrap (the names never force a width)', () => {
    const rules = {other: {ok: true}, vwap: {ok: true}, volume: {ok: true}};
    const buttons = toolbarButtons({indOn: CHART_INDICATORS_DEFAULT, groupsOn: LEVEL_GROUPS_DEFAULT, show: SHOW_DEFAULT, oiOn: {}}, {rules, indexSeries: true, oiSymbol: 'NIFTY'});
    const html = renderToStaticMarkup(<Toolbar d={null} range="1D" timeframe="15minute" onRange={() => {}} onTimeframe={() => {}} onRefresh={() => {}} buttons={buttons} />);
    const bar = html.slice(html.indexOf('data-testid="live-chart-toggles"'));
    const menus = [...bar.matchAll(/<details[^>]*data-toggle-group="([^"]+)"/g)].map(m => m[1]);
    expect(menus.length).toBeGreaterThanOrEqual(3);
    expect(bar).toContain('Most put positions');
    expect(bar).toContain('Most call positions');
    expect(rule('.toggleGroup')).toMatch(/flex-wrap:\s*wrap/);
    expect(rule('.toggle')).toMatch(/white-space:\s*normal/);
  });

  it('on a narrow screen an open menu hangs from the bar, edge to edge, not from its own head', () => {
    expect(rule('.toggleMenu')).toMatch(/position:\s*relative/);            // a wide screen: under its own head, as before
    expect(narrow('.toggleBar')).toMatch(/position:\s*relative/);          // old code: the bar was not the menu's anchor
    expect(narrow('.toggleMenu')).toMatch(/position:\s*static/);
    const open = narrow('.toggleMenu[open] > .toggleGroup');
    expect(open).toMatch(/right:\s*0/);
    expect(open).toMatch(/width:\s*auto/);
    expect(open).toMatch(/max-width:\s*none/);
    expect(rule('.toggleMenu[open] > .toggleGroup')).toMatch(/left:\s*0/);
  });

  it('the closed Help lays out none of its lines', () => {
    expect(rule('.about:not([open]) > :not(summary)')).toMatch(/display:\s*none/);
  });
});
