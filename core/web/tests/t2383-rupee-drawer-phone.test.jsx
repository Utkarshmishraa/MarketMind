// T-2383 (owner answers 30 Oct 07:08 on T-1542): (1) money is the rupee sign everywhere, one shared formatter, no "Rs";
// (2) a Desk card's chart opens in the side drawer, never in place of the Desk's centre; (3) on the phone an alert card
// carries entry, stop and risk so the trader can decide there. Fails on the old code: sentenceMoney wrote "Rs 42,264";
// the Desk chart drawer was the narrow one and its place had no rule of its own; the Alert box's NEW IDEA card said only
// "Entry reached: decide on the Desk". SIMULATED data, fixed clock, no DOM.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

vi.mock('@/components/chart/PairedChart', () => ({ default: () => null }));
vi.mock('next/navigation', () => ({ usePathname: () => '/orchestrator', useRouter: () => ({ push: () => {} }) }));
const { sentenceMoney, kpiMoney } = await import('../lib/ui-core/money.js');
const { deskChartPlace, deskChartDrawer, DESK_CHART_DRAWER } = await import('../components/desk/DeskChart');
const { alertBox, ideaLevelsLine } = await import('../components/alerts-global/alert-box');
const { AlertRow } = await import('../components/alerts-global/AlertBox');
const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const NOW = Date.parse('2026-10-30T05:00:00Z');   // 10:30 IST
const IDEA = { event_id: 'E-1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: '2026-10-30T04:56:00Z',
  payload: { symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: 'I-1',
    contract: { tradingsymbol: 'SIMCO26NOV120CE', option_type: 'CE', lot_size: 100, underlying: 'SIMCO' }, detail: { stop: 100, targets: [150] } },
  risk_gate: { verdict: 'PASS', checks: [] }, desk_action: 'TAKE', why_take: 'Risk checks pass',
  risk_1_lot: { rupees: 2380, text: 'Risk 1 lot: ₹2,380 (costs and slippage in)' } };

describe('T-2383 (1) money is the rupee sign everywhere', () => {
  it('the one formatter writes the rupee sign in sentences and KPIs alike', () => {
    expect(sentenceMoney(42264)).toBe('₹42,264');
    expect(sentenceMoney(-625)).toBe('−₹625');
    expect(sentenceMoney(750, { sign: true })).toBe('+₹750');
    expect(sentenceMoney(0)).toBe('₹0');
    expect(kpiMoney(42264)).toBe('₹42,264');
  });

  it('no web source writes money as "Rs" (the copies are gone)', () => {
    const files = [];
    const walk = dir => readdirSync(dir).forEach(name => {
      const p = path.join(dir, name);
      if (statSync(p).isDirectory()) { if (!['node_modules', '.next', 'tests'].includes(name)) walk(p); }
      else if (/\.(m?jsx?|tsx?)$/.test(name)) files.push(p);
    });
    ['app', 'components', 'lib', 'hooks'].forEach(d => walk(path.join(web, d)));
    const rs = /(?:^|[^\w])Rs\.?\s?(?=[\d$])|['"`]Rs\s/;
    const hits = files.flatMap(f => readFileSync(f, 'utf8').split('\n').map((line, i) => [f, i + 1, line])
      .filter(([, , line]) => rs.test(line.replace(/\/\/.*$/, '')))).map(([f, n]) => `${path.relative(web, f)}:${n}`);
    expect(hits).toEqual([]);
  });
});

describe('T-2383 (2) a Desk card chart opens in the side drawer', () => {
  const desk = M.buildDesk({ session: { mode: 'LIVE', calendar_verified: true }, limits: {},
    monitor: { config: {}, active: [], waiting: [], alerts: [], queue: { items: [IDEA], blocked: [], hard_to_exit: [], held: [], notices: [], watch: [] } } }, { now: NOW });
  const row = desk.byKey.get('q:E-1');

  it('a live contract opens the quick view (a drawer); in TEST the Desk chart drawer; nothing else', () => {
    expect(deskChartPlace(row, false)).toBe('quick-view');
    expect(deskChartPlace(row, true)).toBe('drawer');
    expect(deskChartPlace(null, false)).toBeNull();
    expect(deskChartPlace({ ...row, ideaId: null, token: null, test: true }, true)).toBeNull();
  });

  it('the Desk chart drawer is the wide side drawer (the page stays beside it)', () => {
    const content = deskChartDrawer(row, true);
    expect(content.id).toBe(DESK_CHART_DRAWER);
    expect(content.size).toBe('wide');
    expect(content.title).toMatch(/chart \(reference only\)$/);
  });
});

describe('T-2383 (3) a phone alert card carries entry, stop and risk', () => {
  it('a new idea alert says its entry, stop and the risk for one lot', () => {
    expect(ideaLevelsLine(IDEA)).toBe('Entry 121.68 · Stop 100.00 · Risk 1 lot: ₹2,380 (costs and slippage in)');
    const alert = { event_id: 'E-1', alert_key: 'k-1', event_type: 'ACTIVATED', category: 'OPTION_IDEA', tier: 'action', event_at: new Date(NOW - 60000).toISOString(), idea_id: IDEA.payload.idea_id, tradingsymbol: IDEA.payload.contract.tradingsymbol };
    const box = alertBox({ now: NOW, monitor: { alerts: [alert], active: [], alerts_derived: [], queue: { items: [IDEA] } } });
    expect(box.items[0].levels).toBe(ideaLevelsLine(IDEA));
    const html = renderToStaticMarkup(<AlertRow item={box.items[0]} now={NOW} readOnly />);
    expect(html).toContain('data-testid="alert-levels"');
    expect(html).toContain('Entry 121.68 · Stop 100.00 · Risk 1 lot: ₹2,380');
  });

  it('a level the card does not carry yet is said in words; an approaching idea with nothing set shows no levels line', () => {
    const noRisk = { ...IDEA, risk_1_lot: undefined, payload: { ...IDEA.payload, detail: {} } };
    expect(ideaLevelsLine(noRisk)).toBe('Entry 121.68 · Stop not set yet · Risk not given');
    expect(ideaLevelsLine({ event_id: 'A', payload: { event_type: 'APPROACHING', price: 22950 } })).toBe('');
  });
});
