import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { renderToStaticMarkup } from 'react-dom/server';
import MarketInsightSwitch, { LAYOUT_KEY, chooseLayout, layoutFromQuery, readStoredLayout, writeStoredLayout } from '../components/market-insight/MarketInsightSwitch.jsx';
import { MarketInsightV2View, drawerBody } from '../components/market-insight/v2/MarketInsightV2.jsx';
import { bandAgeLabel } from '../components/market-insight/v2/ContextBand.jsx';
import TickValue, { tickFlash } from '../components/market-insight/v2/TickValue.jsx';
import { ChartDrawer } from '../components/market-insight/v2/parts.jsx';
import { OiButterfly } from '../components/market-insight/v2/Questions.jsx';
import {
  CHART_ENDPOINTS, DRAWERS, QUESTION_IDS, expiryInfo, liquidity, parseDeepLink, pickerContracts, previousTradingDay, requestPlan,
  toLots, tradingSessions, wallsSummary, buildupCounts, countsShort, fmtAge, ageText,
} from '../components/market-insight/v2/model.js';
import { GLOSSARY, TEACH, TOUR } from '../components/market-insight/v2/teach.js';
import { buildContextConfig, parseMarketContext, parseOptionQuality, parseSchedule } from '../components/market-insight/lib/context-config.js';
import { GET as configGET } from '../app/api/market-insight/context/route.js';
import { configDir } from '../components/market-insight/lib/context-dir.js';
import { DataStateBar, StaleAfterContext } from '../components/market-insight/ui.jsx';
import { insightRelayPath } from '../components/market-insight/lib/relay-paths.js';
import { formatOiLakh } from '../components/market-insight/v2/oi-format.js';
import { FIXTURE_RENDERERS, V2_DATA } from './market-insight-v2-fixtures.jsx';
import * as F from './market-insight-fixtures.js';

// T-392 Market insight v2, rendered from SIMULATED payloads in the service's shapes. Test data only.
const HERE = path.dirname(fileURLToPath(import.meta.url));
const CONFIG_DIR = path.resolve(HERE, '../../../../config');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'")
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/\s+/g, ' ');
const noop = () => {};
const actions = new Proxy({}, { get: () => noop });
const UI = { bandWhy: '', aWhy: false, term: '', tour: 0, learn: false };

function view(over = {}) {
  const { data = {}, ui = {}, renderers = FIXTURE_RENDERERS, ...rest } = over;
  return renderToStaticMarkup(<MarketInsightV2View symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null} drawer={null}
    now={F.NOW} actions={actions} renderers={renderers} staleAfter={F.CONTEXT_CONFIG.stale_after_seconds} {...rest}
    ui={{ ...UI, ...ui }} data={{ ...V2_DATA, ...data }} />);
}
const T = over => text(view(over));

describe('T-584 Market insight live feel', () => {
  it('flashes only a changed value in the same cell, no more than once a second', () => {
    expect(tickFlash(100, 101, 0, 2000)).toBe('up');
    expect(tickFlash(100, 99, 0, 2000)).toBe('down');
    expect(tickFlash('100', '101', 0, 2000)).toBe('change');
    expect(tickFlash(100, 100, 0, 2000)).toBeNull();
    expect(tickFlash(100, 101, 1500, 1999)).toBeNull();
    expect(tickFlash(100, 101, 0, 2000, false)).toBeNull(); // a symbol switch is not a price tick
    expect(renderToStaticMarkup(<TickValue identity="NIFTY:spot" value={100}>100</TickValue>)).not.toContain('data-tick-flash');
  });

  it('shows closed time and age, and keeps final-size skeletons before the first context response', () => {
    expect(bandAgeLabel({ kind: 'CLOSED', age: 300 }, '15:30')).toBe('closed · 15:30 · 5 min');
    const loading = view({ data: { indices: { data: null, loading: true } } });   // raw HTML: T() strips the data-skeleton attributes
    expect(loading).toContain('data-skeleton="value"');
    expect(loading).toContain('data-skeleton="sub"');
    expect(loading).toContain('data-skeleton="age"');
  });
});

describe('layout switch (?mi=v1/v2 or a remembered toggle; v2 is the default since D-30, 9 Oct)', () => {
  it('query wins for the visit, then the stored toggle, then v2 (the default)', () => {
    expect(layoutFromQuery('v2')).toBe('v2');
    expect(layoutFromQuery(['V1'])).toBe('v1');
    expect(layoutFromQuery('other')).toBeNull();
    expect(chooseLayout(null, null)).toBe('v2');
    expect(chooseLayout(null, 'v2')).toBe('v2');
    expect(chooseLayout(null, 'v1')).toBe('v1');
    expect(chooseLayout(null, 'junk')).toBe('v2');
    expect(chooseLayout('v1', 'v2')).toBe('v1');
    expect(chooseLayout('v2', 'v1')).toBe('v2');
  });

  it('localStorage is wrapped: blocked storage falls back instead of throwing', () => {
    const blocked = { getItem: () => { throw new Error('SecurityError'); }, setItem: () => { throw new Error('QuotaExceeded'); } };
    expect(readStoredLayout(blocked)).toBeNull();
    expect(writeStoredLayout('v2', blocked)).toBe(false);
    const mem = new Map();
    const ok = { getItem: k => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
    expect(writeStoredLayout('v2', ok)).toBe(true);
    expect(mem.get(LAYOUT_KEY)).toBe('v2');
    expect(readStoredLayout(ok)).toBe('v2');
    expect(readStoredLayout(undefined)).toBeNull();     // no window in node: caught
  });

  it('?mi=v2 renders the v2 layout, ?mi=v1 the old page, no query waits for the stored choice', () => {
    const v2 = renderToStaticMarkup(<MarketInsightSwitch searchParams={{ mi: 'v2' }} />);
    expect(v2).toContain('data-layout="market-insight-v2"');
    expect(text(v2)).toContain('v2 · Back to old page');
    expect(text(v2)).not.toContain('New layout (context first, then questions)');
    expect(readFileSync(path.resolve(HERE, '../components/market-insight/v2/MarketInsightV2.module.css'), 'utf8'))
      .toMatch(/@media \(min-width: 1200px\) and \(max-width: 1440px\)[\s\S]*?\.strip\s*\{\s*flex-wrap:\s*nowrap;\s*\}[\s\S]*?\.controlLearn, \.controlTour\s*\{\s*display:\s*none;/);
    const v1 = text(renderToStaticMarkup(<MarketInsightSwitch searchParams={{ mi: 'v1' }} />));
    expect(v1).toContain('Live ATM ± 2 signals & matrix');                      // the twelve-tab page
    expect(v1).toContain('Use the new layout (v2)');
    expect(renderToStaticMarkup(<MarketInsightSwitch searchParams={{}} />)).toBe('');   // decided after mount
  });

  it('parses the desk deep link and adds a strike outside ATM ±2 to the Q3 picker', () => {
    expect(parseDeepLink({ index: 'banknifty', q: 'Q3', strike: '25200ce' })).toEqual({ index: 'BANKNIFTY', q: 'q3', strike: { strike: 25200, type: 'CE' } });
    expect(parseDeepLink(new URLSearchParams('index=FOO&q=x&strike=abc'))).toEqual({ index: null, q: null, strike: null });
    const picks = pickerContracts(F.CHAIN, { strike: 24800, type: 'PE' });
    expect(picks.filter(c => !c.linked).map(c => `${c.strike}${c.type}`)).toEqual(['24900CE', '24950CE', '25000CE', '25050CE', '25100CE', '24900PE', '24950PE', '25000PE', '25050PE', '25100PE']);
    expect(picks.at(-1)).toMatchObject({ strike: 24800, type: 'PE', linked: true });
    expect(T({ q: 'q3', strike: { strike: 24800, type: 'PE' } })).toContain('24800 PE · deep link');
  });
});

describe('T-534 audit readability fixes', () => {
  it('formats every OI magnitude in lakh units, including values above one crore', () => {
    expect(formatOiLakh(17_500_000)).toBe('175.00');
    expect(formatOiLakh(6_630_000)).toBe('66.30');
    expect(formatOiLakh(-17_500_000, { sign: true })).toBe('-175.00');
    expect(formatOiLakh(17_500_000, { sign: true })).toBe('+175.00');
    expect(formatOiLakh(null)).toBe('—');
    const table = readFileSync(path.resolve(HERE, '../components/market-insight/v2/Questions.jsx'), 'utf8');
    expect(table).toContain('CE ΔOI (L)');
    expect(table).toContain('PE ΔOI (L)');
    expect(table).toMatch(/formatOiLakh\(r\.ce_oi\)/);
    expect(table).toMatch(/formatOiLakh\(r\.pe_oi\)/);
  });

  it('explains that a LIVE source omitted its time stamp', () => {
    expect(ageText({ kind: 'LIVE', age: null })).toBe('time not reported by source');
  });
});

describe('charts only on demand: no chart instance or chart request until a drawer opens', () => {
  const chartish = e => CHART_ENDPOINTS.includes(e);

  it('the request plan has no chart endpoint for any question while no drawer is open', () => {
    for (const q of QUESTION_IDS) expect([...requestPlan({ q })].filter(chartish)).toEqual([]);
    expect([...requestPlan({ q: 'q2', drawer: 'lab' })].filter(chartish)).toEqual(['buildup-lab/dates', 'buildup-lab/strikes', 'buildup-lab/timeline']);
    expect([...requestPlan({ q: 'q5', drawer: 'indexChart' })]).toContain('smart-oi/trend');
    expect([...requestPlan({ q: 'q3', drawer: 'optionChart' })]).toContain('option-chart/candles');
    expect(requestPlan({ q: 'q1' }).has('market/option-chain')).toBe(false);        // question data only for the open question
    expect(requestPlan({ q: 'q3' }).has('market/option-chain')).toBe(true);
  });

  it('self-fetching chart panels are never created while their drawer is closed', () => {
    const spies = Object.fromEntries(Object.keys(FIXTURE_RENDERERS).map(k => [k, vi.fn(FIXTURE_RENDERERS[k])]));
    for (const q of QUESTION_IDS) view({ q, renderers: spies });
    for (const k of ['lab', 'smartOi', 'pvo', 'optionChart', 'indexChart']) expect(spies[k]).not.toHaveBeenCalled();
    const html = view({ q: 'q2', renderers: spies });
    expect(html).not.toContain('role="dialog"');
    expect(html).not.toMatch(/strike quadrant|Candles, Smart OI flow/);
    expect(html).toContain('data-drawer-launcher="lab"');
    view({ q: 'q2', drawer: 'lab', renderers: spies });
    expect(spies.lab).toHaveBeenCalledTimes(1);
    expect(spies.smartOi).not.toHaveBeenCalled();
  });

  it('draws the OI concentration visually and leaves the raw table collapsed by default', () => {
    const q1 = view({ q: 'q1' });
    expect(q1).toContain('Open interest butterfly chart: calls left, puts right, strike in the middle');
    expect(q1).toContain('<details');
    expect(text(q1)).toContain('Table · open interest by strike');
    expect(renderToStaticMarkup(<OiButterfly ctx={{...V2_DATA, symbol: 'NIFTY', data: V2_DATA, baselineText: 'vs previous session'}} />))
      .toContain('data-atm="true"');
    const q5 = view({ q: 'q5' });
    expect(q5).not.toMatch(/<svg[^>]*role="img"|aria-label="[^"]*candles"/i);
    expect(text(q5)).toContain('Open in Live chart');
    expect(view({ q: 'q1', drawer: 'oi' })).toMatch(/aria-label="NIFTY intraday OI timeline"/);
  });

  it('uses a full-height two-column screen with compact question tabs', () => {
    const html = view();
    expect(html).toContain('data-testid="market-insight-screen"');
    expect(html).toContain('class="');
    expect(html).toContain('aria-label="Questions"');
    expect(html).toContain('data-q="q1"');
    expect(html).toContain('OI concentration · NIFTY');
  });

  it('a closed drawer never calls its render function', () => {
    const body = vi.fn(() => <div>chart</div>);
    expect(renderToStaticMarkup(<ChartDrawer id="indexChart" open={false} onClose={noop}>{body}</ChartDrawer>)).toBe('');
    expect(body).not.toHaveBeenCalled();
    expect(text(renderToStaticMarkup(<ChartDrawer id="indexChart" open onClose={noop}>{body}</ChartDrawer>))).toContain('Reference only. Kite-derived. Esc closes.');
    expect(body).toHaveBeenCalledTimes(1);
    expect(Object.keys(DRAWERS).map(id => drawerBody(id, { symbol: 'NIFTY', symbols: ['NIFTY'], data: {}, renderers: FIXTURE_RENDERERS, actions, strike: null }, null) !== undefined)).not.toContain(false);
  });
});

describe('one shared stale limit, read from config (never hard-coded)', () => {
  const files = name => readFileSync(path.join(CONFIG_DIR, name), 'utf8');

  it('the config parser reads stale_after_seconds from market_context.yaml (any value, not a constant)', () => {
    const real = files('market_context.yaml');
    const want = Number(/^stale_after_seconds:\s*(\d+)/m.exec(real)[1]);
    expect(parseMarketContext(real).stale_after_seconds).toBe(want);
    expect(parseMarketContext('stale_after_seconds: 77\nwalls:\n  near_wall_pct: 0.5\n').stale_after_seconds).toBe(77);
    expect(parseMarketContext('# nothing here').stale_after_seconds).toBeNull();
    const cfg = buildContextConfig({ marketContext: 'cache_seconds: 15\n', risk: '', calendar: '{}', schedule: '' });
    expect(cfg.stale_after_seconds).toBeNull();
    expect(cfg.problems.join(' ')).toMatch(/stale_after_seconds not readable/);
  });

  it('the route serves the real config files (stale limit, option floors, holidays, session era)', async () => {
    expect(configDir(path.resolve(HERE, '..'), {})).toBe(CONFIG_DIR);
    const prev = process.env.MIA_CONFIG_DIR;
    process.env.MIA_CONFIG_DIR = CONFIG_DIR;
    try {
      const body = await (await configGET()).json();
      expect(body.stale_after_seconds).toBe(parseMarketContext(files('market_context.yaml')).stale_after_seconds);
      expect(body.stale_source).toMatch(/market_context\.yaml/);
      expect(body.option_quality.max_bid_ask_spread_percent).toBe(parseOptionQuality(files('risk.yaml')).max_bid_ask_spread_percent);
      expect(body.holidays).toContain('2026-10-20');
      expect(body.schedule).toMatchObject({ index_frozen: ['15:15', '15:35'], fo_continuous: ['09:15', '15:40'], expiry_instant: '15:30' });
      expect(body.problems).toEqual([]);
    } finally {
      if (prev === undefined) delete process.env.MIA_CONFIG_DIR; else process.env.MIA_CONFIG_DIR = prev;
    }
  });

  it('the band and every panel use the provided limit; without it nothing is called LIVE', () => {
    const at = Date.parse(F.OI.timestamp);
    const band = over => T({ now: at + 90000, ...over });
    expect(band({ staleAfter: 180 })).toMatch(/LIVE · 90 s/);
    expect(band({ staleAfter: 60 })).toMatch(/Stale \(2 min old\)/);
    const unknown = band({ staleAfter: null });
    expect(unknown).toContain('stale limit not loaded');
    expect(unknown).not.toMatch(/LIVE · 90 s/);
    const bar = st => text(renderToStaticMarkup(<StaleAfterContext.Provider value={st}><DataStateBar data={F.OI} loading={false} session={F.OPEN} now={at + 90000} /></StaleAfterContext.Provider>));
    expect(bar(180)).toContain('Live');
    expect(bar(60)).toContain('Stale');
    expect(bar(null)).toContain('Age 90 s (stale limit not loaded)');
  });

  it('no v2 source file writes a stale limit of its own', () => {
    const dir = path.resolve(HERE, '../components/market-insight/v2');
    for (const f of readdirSync(dir).filter(n => /\.(js|jsx)$/.test(n))) {
      const src = readFileSync(path.join(dir, f), 'utf8');
      expect(src, f).not.toMatch(/STALE_AFTER_SECONDS/);
      expect(src, f).not.toMatch(/stale_?after\w*\s*[:=]\s*\d/i);
    }
  });

  it('the Insight relay allow-list is unchanged: the config route is a separate read-only handler', () => {
    expect(insightRelayPath(['context'])).toBeNull();
    const route = readFileSync(path.resolve(HERE, '../app/api/market-insight/context/route.js'), 'utf8');
    expect(route).not.toMatch(/export async function (POST|PUT|PATCH|DELETE)|writeFile|appendFile|fetch\(/);
  });
});

describe('expiry with the holiday shift, from the exchange calendar', () => {
  const H = F.CONTEXT_CONFIG.holidays;
  it('moves a series to the previous trading day when the next day is a holiday (Mon 19 Oct, 20 Oct holiday)', () => {
    const e = expiryInfo({ expiry: '2026-10-19', today: '2026-10-14', holidays: H, holidaysYear: 2026 });
    expect(e).toMatchObject({ label: 'Mon 19 Oct', shift: { holiday: '2026-10-20', label: 'Tue 20 Oct' }, sessionsLeft: 4, isExpiryDay: false });
    expect(expiryInfo({ expiry: '2026-10-13', today: '2026-10-08', holidays: H, holidaysYear: 2026 })).toMatchObject({ label: 'Tue 13 Oct', shift: null, sessionsLeft: 4 });
    expect(expiryInfo({ expiry: '2027-01-05', today: '2026-12-30', holidays: H, holidaysYear: 2026 })).toMatchObject({ sessionsLeft: null, holidaysKnown: false });
    expect(expiryInfo({ expiry: null }).known).toBe(false);
    expect(tradingSessions('2026-10-01', '2026-10-06', H)).toBe(3);         // 2 Oct holiday, weekend skipped
    expect(previousTradingDay('2026-10-05', H)).toBe('2026-10-01');
  });

  it('the band and Q3 show the shifted date, the holiday and the sessions left', () => {
    const data = { oi: F.q({ ...F.OI, expiry: '2026-10-19' }), session: F.q({ ...F.OPEN, current_date_ist: '2026-10-14' }) };
    const t = T({ data });
    expect(t).toContain('Mon 19 Oct');
    expect(t).toContain('holiday shift: Tue 20 Oct is an exchange holiday');
    expect(t).toContain('4 trading sessions incl. today');
    expect(T({ data, ui: { bandWhy: 'expiry' } })).toContain('because Tue 20 Oct is an exchange holiday (mia/config/market_calendar.json)');
    expect(T({ q: 'q3', data })).toContain('Mon 19 Oct · 4 trading sessions incl. today');
  });

  it('expiry day: settles on the index close, IV and theta unstable, no automatic series switch', () => {
    const t = T({ data: { oi: F.q({ ...F.OI, expiry: '2026-10-07' }) } });
    expect(t).toContain('EXPIRY DAY');
    expect(t).toContain('No automatic switch to the next series');
    expect(t).toContain('under 1 day to the 15:30 instant');
  });

  it('the ΔOI baseline names the previous session from the same calendar', () => {
    expect(T({ q: 'q2' })).toContain('Build-up near the money · ATM ±2 · vs previous session (06 Oct)');
  });
});

describe('spot frozen from 15:15', () => {
  const frozen = { session: F.q({ ...F.OPEN, index_frozen: true, current_time_ist: '15:20:00', current_date_ist: '2026-10-07' }) };
  it('spot-based values read UNAVAILABLE; futures proxy is UNAVAILABLE because the feed has none', () => {
    const t = T({ data: frozen });
    expect(t).toContain('SPOT FROZEN');
    expect(t).toContain('Index spot is frozen from 15:15 to 15:35 (closing auction). Spot-based values read UNAVAILABLE. The expiring series settles on the 15:30 index close; options trade to 15:40.');
    expect(t).toContain('NIFTY FUT as a live proxy: UNAVAILABLE (not in the Insight feed)');
    expect(t).toContain('FROZEN 25,010.5');
    expect(t).toContain('distance UNAVAILABLE');
    expect(T({ q: 'q3', data: frozen })).toContain('UNAVAILABLE after the index freeze');
    expect(T({ q: 'q1', data: frozen })).toContain('UNAVAILABLE (spot frozen)');
    expect(wallsSummary(F.OI, { spot: 25010.5, frozen: true }).call.distance).toBeNull();
  });
});

describe('context band and questions', () => {
  it('six band cards with named PCR windows, counts per side and the flow index under its own name', () => {
    const t = T({});
    for (const part of ['Spot · ATM', 'Expiry', 'PCR by window', 'Largest OI', 'Build-up ATM ±2', 'Flow agreement · data',
      '1.13 · 1.12', 'ATM ±2 strikes corridor · recorded ATM ±20 window', '24900 / 25200', 'call +189.5 pts (WEAK, margin 6.1%)',
      'C LB 2 · SB 1 | P LB 1 · SC 1 · UN 1', '40 / 100', 'flow index, not a probability', 'stale limit 180 s', 'Kite-derived']) expect(t).toContain(part);
    expect(t).not.toMatch(/\bsupport\b.*\bresistance\b.*band|lean bullish|all quoted/i);
    expect(countsShort(buildupCounts(F.ATM.data[0]).ce)).toBe('LB 2 · SB 1');
  });

  it('one "why?" overlay at a time', () => {
    const html = view({ ui: { bandWhy: 'pcr' } });
    expect((html.match(/class="[^"]*popover/g) || []).length).toBe(1);
    expect(text(html)).toContain('Two windows, two numbers; neither is a signal');
  });

  it('Q1: OI by strike in L units and lots, concentrations with runner-up and WEAK, the walls caveat', () => {
    const t = T({ q: 'q1' });
    for (const part of ['Where is open interest concentrated?', 'CE OI (lots)', '1,05,333', '95.00 L', 'margin 6.1% over 25100: WEAK, it can flip',
      'runner-up 24800 · margin 22.5%', 'no evidence', 'Max pain 24950 (descriptive)', 'Movement through the day UNAVAILABLE', 'Lots = units ÷ 75']) expect(t).toContain(part);
    expect(toLots(7900000, 75)).toBe(105333);
    expect(toLots(7900000, null)).toBeNull();
    expect([fmtAge(42), fmtAge(600), fmtAge(30734)]).toEqual(['42 s', '10 min', '8 h 32 min']);
  });

  it('Q2: build-up table both sides, counts, flow and writer pressure', () => {
    const t = T({ q: 'q2' });
    for (const part of ['Who is building positions?', 'calls 2 long buildup (24950, 25000), 1 short buildup (25050)', 'Strike PCR', 'BALANCED OI',
      '52.8% PE : 47.2% CE', 'Flow agreement index', 'Consistent with, not proof of, who traded']) expect(t).toContain(part);
  });

  it('Q3: bid/ask from depth, spread in ₹, ₹/lot and % against the config limit, lots, cost of 1 lot', () => {
    const t = T({ q: 'q3' });
    for (const part of ['Is this option liquid, and what does it cost?', '120.4 / 120.6', '₹0.20 = ₹15.00/lot · 0.17% of premium (limit 2%, UNVALIDATED)',
      '32.00 L units · 42,667 lots', '₹9,037.5 (premium × lot 75)', 'percentile n/a until 20 sessions (T-320)', 'call 25200 (WEAK) · 200 pts above the strike',
      'volume ≥ 100 · OI ≥ 500', 'Delta / theta per lot (model) UNAVAILABLE']) expect(t).toContain(part);
    expect(liquidity({ lastPrice: 10 }, { lotSize: 75, maxSpreadPct: 2 }).spread).toBeNull();
  });

  it('Q4: rule readings unvalidated, rule agreement index under its own name, scores uncalibrated', () => {
    const t = T({ q: 'q4' });
    for (const part of ['What do the rules read?', 'Rule match (unvalidated): BUY CE 25000', 'No rule met', 'Rule agreement index', '25 / 100 · not a probability',
      'Radar weights (uncalibrated)', 'No rule here has a measured edge', 'different number from the flow agreement index']) expect(t).toContain(part);
  });

  it('Q5: numbers answer; futures, VWAP and previous high/low UNAVAILABLE with reasons', () => {
    const t = T({ q: 'q5' });
    for (const part of ['NIFTY is +60.25 (+0.24%) vs the previous close, between the largest OI strikes 24900 and 25200', '24,960.0 / 25,040.0 / 24,940.0',
      'UNAVAILABLE / UNAVAILABLE / 24,950.25', 'India VIX 11.20', 'context only (D-005)', '31 up / 19 down · 50 quoted', 'NIFTY FUT and basis UNAVAILABLE',
      'Index VWAP UNAVAILABLE (an index has no volume, D-002)']) expect(t).toContain(part);
  });

  it('Reference: seller view collapsed, model POP labelled, paper bot not applicable', () => {
    const html = view({ q: 'ref' });
    expect(html).toMatch(/<details[^>]*>\s*<summary[^>]*>Seller view \(reference, not MarketMind/);
    expect(html).not.toMatch(/<details[^>]*open/);
    const t = text(html);
    expect(t).toContain('not a measured hit rate');
    expect(t).toContain("MarketMind's ideas are long options only");
    expect(t).toContain('NOT APPLICABLE');
  });

  it('labels demo / simulated sources outside market hours; withholds them while the market is live (8 Oct)', () => {
    const demo = { indices: F.q({ ...F.INDICES, source: 'DEMO_REPLAY' }) };
    expect(T({ data: demo, testStatus: { available: true, market_live: false } })).toContain('DEMO DATA');
    const live = T({ data: demo, testStatus: { available: false, market_live: true, reason: 'MARKET_SESSION_LIVE' } });
    expect(live).toContain('NO LIVE DATA');
    expect(live).not.toContain('DEMO DATA');
    expect(T({ data: demo })).toContain('NO LIVE DATA');   // no status: fails closed
    expect(T({})).not.toContain('DEMO DATA');
    expect(T({})).not.toContain('NO LIVE DATA');
  });
});

describe('teaching layer', () => {
  it('every term used by a question exists in the glossary; the tour has five steps', () => {
    for (const t of Object.values(TEACH)) for (const term of t.terms) expect(GLOSSARY[term], term).toBeTruthy();
    expect(TOUR).toHaveLength(5);
    expect(new Set(TOUR.map(s => s.target))).toEqual(new Set(['band', 'questions', 'answer', 'drawers', 'desk']));
  });

  it('Learn mode adds the Learn line; why these readings; glossary card; tour banner', () => {
    expect(T({ q: 'q2' })).not.toContain('Learn: Short build-up');
    expect(T({ q: 'q2', ui: { learn: true } })).toContain('Learn: Short build-up = price down with OI up: consistent with new writing, not proof');
    expect(T({ q: 'q1', ui: { aWhy: true } })).toContain('the concentrations are the top strike per side with their runner-up');
    expect(T({ ui: { term: 'pcr' } })).toContain('A high PCR can mean put writing or put hedging; OI cannot tell which.');
    const tour = view({ ui: { tour: 1 } });
    expect(text(tour)).toContain('Tour 1 of 5');
    expect(tour).toMatch(/class="[^"]*tourTarget[^"]*" data-tour="band"/);
  });

  it('teaches no threshold as a signal and no support/resistance claim', () => {
    const all = [...Object.values(GLOSSARY).flatMap(g => [g.plain, g.product]), ...Object.values(TEACH).flatMap(t => [t.why, t.learn])].join(' ');
    expect(all).not.toMatch(/\b(0\.7|1\.2|1\.0)\b|bullish above|bearish below|price will/i);
    expect(all.replace(/No evidence it acts as support or resistance/g, '')).not.toMatch(/acts as (support|resistance)/i);
    expect(GLOSSARY.maxpain.plain).toMatch(/summed intrinsic value/);
  });
});

describe('config parsers', () => {
  afterEach(() => vi.unstubAllGlobals());
  it('reads option floors and the current session era only', () => {
    const risk = readFileSync(path.join(CONFIG_DIR, 'risk.yaml'), 'utf8');
    const sched = readFileSync(path.join(CONFIG_DIR, 'session_schedule.yaml'), 'utf8');
    const val = key => Number(new RegExp(String.raw`^option_quality:[\s\S]*?^ {2}${key}:\s*([\d.]+)`, 'm').exec(risk.replace(/\r/g, ''))[1]);
    expect(parseOptionQuality(risk)).toEqual({ max_bid_ask_spread_percent: val('max_bid_ask_spread_percent'), min_option_volume: val('min_option_volume'), min_option_oi: val('min_option_oi') });
    const crlf = x => x.replace(/\r?\n/g, '\r\n');
    expect(parseOptionQuality(crlf(risk))).toEqual(parseOptionQuality(risk));
    expect(parseSchedule(crlf(sched))).toEqual(parseSchedule(sched));
    expect(parseMarketContext(crlf('stale_after_seconds: 99\n')).stale_after_seconds).toBe(99);
    const sch = parseSchedule(sched);
    expect(sch.era).toBe('NSE-CAS-2026-08');
    expect(parseSchedule('eras:\n  - id: "X"\n    valid_to: "2020-01-01"\n').era).toBeNull();
  });
});
