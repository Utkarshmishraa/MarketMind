// T-2173 (live 29 Oct 07:15, real phones 384 px and ~698 px wide, plus 800 x 384 sideways): the shared KPI strip scrolled
// sideways with a scrollbar on every page, the Dashboard "Sectors up" line read "Building le…", and the Portfolio Kite
// holdings table (688 px of content in a 327 px box) scrolled sideways. On a phone the KPIs wrap into rows of tiles sized
// from the layout config, the leading sector is never cut, and each Kite holding is a card. Fails on the old code.
import {readFileSync, readdirSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';
import {phoneMediaQuery} from '../lib/ui-core/breakpoint.js';
import {dashboardKpis} from '../components/dashboard/template.js';

vi.mock('@/lib/api-client', () => ({
  getPortfolioInsights: async () => ({}), getLivePrices: async () => ({prices: []}), getKiteConnection: async () => ({}),
  getKiteHoldingsResult: async () => ({}), subscribeLivePricesStream: () => ({close() {}}),
}));
vi.mock('next/dynamic', () => ({default: () => () => null}));
const {KiteHoldingsTable} = await import('../components/portfolio/PortfolioPage.jsx');

const web = path.join(__dirname, '..');
const read = rel => readFileSync(path.join(web, rel), 'utf8');
// the body of the one phone @media block of a stylesheet (balanced braces)
function phoneBlock(css) {
  const at = css.indexOf(`@media ${phoneMediaQuery(LAYOUT)} {`);
  expect(at, 'the stylesheet has a phone block on the one phone query').toBeGreaterThan(-1);
  let depth = 0;
  for (let i = css.indexOf('{', at); i < css.length; i += 1) {
    if (css[i] === '{') depth += 1;
    if (css[i] === '}' && --depth === 0) return css.slice(at, i);
  }
  return css.slice(at);
}
// T-2178: the KPI wrap rules are one block for every width up to the phone landscape bound (phones and medium screens)
function kpiBlock(css) {
  const at = css.indexOf(`@media (max-width: ${LAYOUT.bp.phone.landscapeMaxWidth}px) {`);
  expect(at, 'ui.css has the one KPI wrap block').toBeGreaterThan(-1);
  return css.slice(at, css.indexOf('\n}', at));
}
const rule = (block, selector) => {
  const m = block.match(new RegExp(`(?:^|\\n)\\s*${selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} \\{([^}]*)\\}`));
  return m ? m[1] : '';
};
const cssFiles = dir => readdirSync(dir, {withFileTypes: true}).flatMap(e => {
  const full = path.join(dir, e.name);
  if (e.isDirectory()) return e.name === 'node_modules' || e.name.startsWith('.') ? [] : cssFiles(full);
  return e.name.endsWith('.css') ? [full] : [];
});

describe('T-2173 phone: KPI tiles wrap, no sideways scroll', () => {
  it('the shared phone KPI strip wraps into auto-fit columns of the layout tile width, never a sideways row', () => {
    const kpis = rule(kpiBlock(read('lib/ui-core/ui.css')), '.ui-kpis');
    expect(kpis).toMatch(/grid-template-columns:\s*repeat\(auto-fit, minmax\(min\(var\(--kpi-w\), 100%\), 1fr\)\)/);
    expect(kpis).toMatch(/grid-auto-flow:\s*row/);
    expect(kpis).not.toMatch(/grid-auto-flow:\s*column|overflow-x:\s*auto|grid-auto-columns/);
    expect(read('app/ui-tokens.css')).toContain(`--kpi-w: ${LAYOUT.bp.phone.kpiWidth}px;`);
  });

  it('a 384 px phone fits two tiles a row (the auto-fit count from the layout numbers)', () => {
    const {kpiWidth, gap, pad} = LAYOUT.bp.phone;
    const inner = 384 - 4 * pad;   // page and strip padding on both sides
    expect(Math.floor((inner + gap) / (kpiWidth + gap))).toBe(2);
  });

  it('no stylesheet makes the KPI strip a sideways scroller again (Dashboard copy deleted, swipe hint gone)', () => {
    const files = [...cssFiles(path.join(web, 'app')), ...cssFiles(path.join(web, 'components')), ...cssFiles(path.join(web, 'lib'))];
    const scroller = files.filter(f => /\.ui-kpis\)?\s*\{[^}]*(overflow-x:\s*auto|scrollbar-width)/.test(readFileSync(f, 'utf8')))
      .map(f => path.relative(web, f));
    expect(scroller).toEqual([]);
    expect(read('components/dashboard/Dashboard.jsx')).not.toContain('Swipe for more');
  });

  it('the KPI strip counts a sideways phone (800 x 384) as a phone: every KPI is shown, none folded away', () => {
    const src = read('components/ui/KpiStrip.tsx');
    expect(src).toContain('window.matchMedia(phoneMediaQuery(LAYOUT)).matches');
  });

  it('a phone KPI change line may wrap; it is never forced onto one line past its tile', () => {
    expect(rule(kpiBlock(read('lib/ui-core/ui.css')), '.ui-kpi-change')).toMatch(/min-width:\s*0;[^}]*overflow-wrap:\s*break-word/);   // T-2357
  });
});

describe('T-2173 Dashboard "Sectors up": the leading sector is read in full', () => {
  it('shows "Building leads", never "Building le…"', () => {
    const view = {sectors: [{name: 'Construction', label: 'Building', avg: 1.4}, {name: 'Metals & Mining', label: 'Metals', avg: -0.3}]};
    const sectors = dashboardKpis(view).find(k => k.id === 'sectors');
    expect(sectors.change).toBe('Building leads');
    expect(sectors.change).not.toContain('…');
  });
});

describe('T-2173 Portfolio: Kite holdings are cards on a phone', () => {
  const KITE_ROWS = [{symbol: 'RELIANCE', quantity: 1, avgPrice: 1200, ltp: 1250, pnl: 50, dayChangePct: 0.8, exchange: 'NSE'}];

  it('each value cell names its column so a card reads label / value, and no inline cell padding fights the phone CSS', () => {
    const html = renderToStaticMarkup(<KiteHoldingsTable rows={KITE_ROWS} showRupees />);
    for (const label of ['QTY', 'AVG COST', 'LTP', 'DAY CHG%', 'P&amp;L']) expect(html).toContain(`data-label="${label}"`);
    expect(html).not.toMatch(/<t[dh][^>]*style="[^"]*padding/);
  });

  it('on the one phone query the table becomes wrapping cards with no sideways scroll', () => {
    const phone = phoneBlock(read('app/portfolio/portfolio.module.css'));
    expect(rule(phone, '.kiteCards')).toMatch(/overflow:\s*visible/);
    expect(rule(phone, '.kiteCards :is(table, tbody, tr, td)')).toMatch(/display:\s*block/);
    expect(rule(phone, '.kiteCards tbody')).toMatch(/repeat\(auto-fit, minmax\(min\(var\(--card-min-w\), 100%\), 1fr\)\)/);
    expect(rule(phone, '.kiteCards td')).toMatch(/white-space:\s*normal/);
    expect(rule(phone, '.kiteVisual')).toMatch(/grid-template-columns:\s*minmax\(0, 1fr\)/);
  });
});
