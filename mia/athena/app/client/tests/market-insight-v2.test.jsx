import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { renderToStaticMarkup } from 'react-dom/server';
import MarketInsightSwitch from '../components/market-insight/MarketInsightSwitch.jsx';
import { MarketInsightV2View, drawerBody, onTabKey } from '../components/market-insight/v2/MarketInsightV2.jsx';
import { bandAgeLabel } from '../components/market-insight/v2/ContextBand.jsx';
import TickValue, { tickFlash } from '../components/market-insight/v2/TickValue.jsx';
import { ChartDrawer } from '../components/market-insight/v2/parts.jsx';
import { LiquidityVisual } from '../components/market-insight/v2/Questions.jsx';
import OiLadder, { ladderRows, spotPosition } from '../components/market-insight/v2/OiLadder.jsx';
import {
  CHART_ENDPOINTS, DRAWERS, QUESTIONS, QUESTION_IDS, expiryInfo, liquidity, liquidityChecks, parseDeepLink, pickerContracts, previousTradingDay, requestPlan,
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

describe('single Market insight page', () => {
  it('renders the new layout for legacy query strings and never mounts the retired page', () => {
    const v2 = renderToStaticMarkup(<MarketInsightSwitch searchParams={{ mi: 'v1' }} />);
    expect(v2).toContain('data-layout="market-insight-v2"');
    expect(text(v2)).not.toContain('Use the new layout (v2)');
    expect(text(v2)).not.toContain('Back to old page');
    expect(text(v2)).not.toContain('Live ATM ± 2 signals & matrix');
    expect(readFileSync(path.resolve(HERE, '../components/market-insight/v2/MarketInsightV2.module.css'), 'utf8'))
      .toMatch(/@media \(min-width: 1200px\) and \(max-width: 1440px\)[\s\S]*?\.strip\s*\{\s*flex-wrap:\s*nowrap;\s*\}[\s\S]*?\.controlLearn, \.controlTour\s*\{\s*display:\s*none;/);
    expect(renderToStaticMarkup(<MarketInsightSwitch searchParams={{}} />)).toContain('data-layout="market-insight-v2"');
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

  it('draws OI concentration and opens the full strike table by default', () => {
    const q1 = view({ q: 'q1' });
    expect(q1).toContain('OI ladder: 21 strikes, calls left, puts right');   // T-895: was the ATM ±4 butterfly
    expect(q1).toMatch(/<details[^>]* open/);
    expect(text(q1)).toContain('Table · open interest by strike');
    expect(renderToStaticMarkup(<OiLadder ctx={{ symbol: 'NIFTY', data: V2_DATA, frozen: { frozen: false }, lotSize: 75, baselineText: 'vs previous session', session: F.OPEN, now: F.NOW, staleAfter: 180 }} />))
      .toContain('data-atm="true"');
    const q5 = view({ q: 'q5' });
    expect(q5).not.toMatch(/<svg[^>]*role="img"|aria-label="[^"]*candles"/i);
    expect(text(q5)).toContain('Open in Live chart');
    expect(view({ q: 'q1', drawer: 'oi' })).toMatch(/aria-label="NIFTY intraday OI timeline"/);
    const css = readFileSync(path.resolve(HERE, '../components/market-insight/v2/MarketInsightV2.module.css'), 'utf8');
    expect(css).toMatch(/\.ladderBody\s*\{\s*flex:\s*1 1 0;\s*\}/);   // the 21 rows share the column height
  });

  it('uses a full-height two-column screen with compact question tabs', () => {
    const html = view();
    expect(html).toContain('data-testid="market-insight-screen"');
    expect(html).toContain('class="');
    expect(html).toContain('aria-label="Questions"');
    expect(html).toContain('data-q="q1"');
    expect(html).toContain('OI ladder · ±10');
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
    // T-895: each card's freshness chip is a glyph + word + age; the state's own wording stays in the chip's title
    expect(band({ staleAfter: 180 })).toMatch(/● LIVE 90 s/);
    expect(band({ staleAfter: 60 })).toMatch(/⏸ STALE 90 s/);
    expect(view({ now: at + 90000, staleAfter: 60 })).toContain('title="Stale (2 min old)');
    const unknown = band({ staleAfter: null });
    expect(unknown).toMatch(/\? UNCHECKED 90 s/);
    expect(view({ now: at + 90000, staleAfter: null })).toContain('stale limit not loaded');
    expect(unknown).not.toMatch(/LIVE 90 s/);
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
    expect(t).toContain('4 sessions');                                     // T-895: the card shows the count, its ⓘ the sentence
    expect(view({ data })).toContain('title="holiday shift: Tue 20 Oct is an exchange holiday"');
    const why = T({ data, ui: { bandWhy: 'expiry' } });
    expect(why).toContain('holiday shift: Tue 20 Oct is an exchange holiday');
    expect(why).toContain('4 trading sessions incl. today');
    expect(why).toContain('because Tue 20 Oct is an exchange holiday (mia/config/market_calendar.json)');
    expect(T({ q: 'q3', data })).toContain('Mon 19 Oct · 4 trading sessions incl. today');
  });

  it('expiry day: settles on the index close, IV and theta unstable, no automatic series switch', () => {
    const t = T({ data: { oi: F.q({ ...F.OI, expiry: '2026-10-07' }) } });
    expect(t).toContain('EXPIRY DAY');
    expect(t).toContain('No automatic switch to the next series');
    expect(t).toContain('under 1 day to the 15:30 instant');
  });

  it('the chain ΔOI baseline names the previous session; the ATM build-up names its same-day window (T-898)', () => {
    expect(T({ q: 'q1' })).toContain('vs previous session (06 Oct)');          // live chain ΔOI: previous session's close
    const all = T({ q: 'q2' });
    const q2 = all.slice(all.indexOf('Who is building positions?'));       // the question view (the OI butterfly is chain ΔOI)
    // T-898 (audit M18): was 'Build-up near the money · ATM ±2 · vs previous session (06 Oct)'; the classes are since 09:15 today
    expect(q2).toContain('Build-up near the money · ATM ±2 · since 09:15 today');
    expect(q2).not.toContain('vs previous session');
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
    expect(t).toContain('PE n/a · CE n/a');                                // T-895: largest-OI distances in the band
    expect(t).toContain('distance n/a');                                   // max pain distance
    expect(T({ data: frozen, ui: { bandWhy: 'walls' } })).toContain('Distance UNAVAILABLE (spot frozen)');
    expect(T({ q: 'q3', data: frozen })).toContain('UNAVAILABLE after the index freeze');
    expect(T({ q: 'q1', data: frozen })).toContain('UNAVAILABLE (spot frozen)');
    expect(wallsSummary(F.OI, { spot: 25010.5, frozen: true }).call.distance).toBeNull();
  });
});

describe('context band and questions', () => {
  it('six band cards: spot, expiry, PCR per named window, largest OI, max pain, build-up glyphs; each with a freshness chip (T-895)', () => {
    const html = view({});
    const t = text(html);
    // T-895: the flow agreement card moved to Reference (UNSOURCED flow index); max pain took its place
    for (const part of ['Spot', 'Expiry', 'PCR (OI)', 'Largest OI', 'Max pain', 'Build-up ±2',
      '1.13 ±2', '1.12 ±20', '24900 / 25200', 'PE -110 · CE +190', 'WEAK', '24950', '-60.5 pts', 'descriptive',
      'CE ◆2 ▼1 PE ◆1 ◇1 □1', 'since 09:15 today', 'Kite-derived']) expect(t).toContain(part);
    expect((html.match(/data-fresh="true"/g) || []).length).toBeGreaterThanOrEqual(6);
    const bandText = text(html.slice(html.indexOf('data-tour="band"'), html.indexOf('data-testid="mi-content-row"')));
    expect((bandText.match(/● LIVE 30 s/g) || []).length).toBe(5);                  // the index payload carries no stamp:
    expect(t).toContain('● LIVE time n/a');                                    // its age is never invented
    expect(html).toContain('title="WEAK: the service&#x27;s flag, margin over the runner-up 6.1% (CE); UNCALIBRATED"');
    expect(html).toContain('title="Short build-up: 1 (25050)"');
    expect(t).not.toContain('Flow agreement · data');
    expect(t).not.toMatch(/\bsupport\b.*\bresistance\b.*band|lean bullish|all quoted/i);
    expect(countsShort(buildupCounts(F.ATM.data[0]).ce)).toBe('LB 2 · SB 1');
    // the PCR card's ⓘ names both windows
    expect(T({ ui: { bandWhy: 'pcr' } })).toContain('1.13 puts per call over the ATM ±2 strikes corridor; 1.12 over the recorded ATM ±20 window');
  });

  it('closed: the chip names the payload stamp, never a constant close time (T-895, audit P3)', () => {
    const t = T({ data: { session: F.q({ ...F.CLOSED, current_date_ist: '2026-10-07' }) }, now: Date.parse('2026-10-07T18:05:00+05:30') });
    expect(t).toContain('◷ CLOSED · as of 10:04');
    expect(t).not.toContain('closed · 15:30');
  });

  it('one "why?" overlay at a time', () => {
    const html = view({ ui: { bandWhy: 'pcr' } });
    expect((html.match(/class="[^"]*popover/g) || []).length).toBe(1);
    expect(text(html)).toContain('Two windows, two numbers; neither is a signal');
  });

  it('Q1: OI by strike in L units and lots, concentrations with runner-up and WEAK, the walls caveat', () => {
    const t = T({ q: 'q1' });
    for (const part of ['Where is open interest concentrated?', 'CE OI (L · lots)', '1,05,333 lots', '95.00 L', 'margin 6.1% over 25100: WEAK, it can flip',
      'runner-up 24800 · margin 22.5%', 'no evidence', 'Max pain 24950 (descriptive)', 'Movement through the day UNAVAILABLE', 'Lots = units ÷ 75']) expect(t).toContain(part);
    expect(toLots(7900000, 75)).toBe(105333);
    expect(toLots(7900000, null)).toBeNull();
    expect([fmtAge(42), fmtAge(600), fmtAge(30734)]).toEqual(['42 s', '10 min', '8 h 32 min']);
  });

  it('Q2: build-up table both sides, counts, flow and writer pressure', () => {
    const t = T({ q: 'q2' });
    // T-898 (audit M6a / M7a): was 'BALANCED OI' (dominant writer) and '52.8% PE : 47.2% CE' (writer pressure); OI shows no writer
    for (const part of ['Who is building positions?', 'calls 2 long buildup (24950, 25000), 1 short buildup (25050)', 'Strike PCR', 'Share of open OI',
      'calls 47.2 % · puts 52.8 %', 'Strike PCR at ATM 1.11', 'Flow agreement index', 'Consistent with, not proof of, who traded']) expect(t).toContain(part);
    expect(t).not.toMatch(/[Ww]riter pressure|[Dd]ominant writer|[Dd]ominant side/);
  });

  it('Q3: bid/ask from depth, spread in ₹, ₹/lot and % against the config limit, lots, cost of 1 lot', () => {
    const t = T({ q: 'q3' });
    for (const part of ['Is this option liquid, and what does it cost?', 'bid 120.4', 'ask 120.6', '₹0.20 · 0.17% of mid · ₹15.00/lot', 'limit ≤ 2%',
      '42,667 lots · 32.00 L units', 'limit ≥ 100 lots', 'limit ≥ 500 lots', '₹9,037.5 (premium × lot 75)', 'percentile n/a until 20 sessions (T-320)',
      'Largest call OI 25200 (WEAK) · 200 pts above the strike', 'model IV (spot, no dividend) ⓘ', 'risk.yaml option_quality (UNVALIDATED)',
      'Delta / theta per lot (model) UNAVAILABLE']) expect(t).toContain(part);
    expect(t).not.toContain('in the way');   // T-898 (audit M15): was 'Largest OI in the way'
    expect(liquidity({ lastPrice: 10 }, { lotSize: 75, maxSpreadPct: 2 }).spread).toBeNull();
  });

  it('Q4: rule readings unvalidated, rule agreement index under its own name, scores uncalibrated', () => {
    const t = T({ q: 'q4' });
    // T-898 (audit M25b): was 'Rule match (unvalidated): BUY CE 25000'
    for (const part of ['What do the rules read?', 'Rule match (unvalidated): pattern: call-side confluence 72 (UNCALIBRATED) · 25000 CE long build-up',
      'No rule met', 'Rule agreement index', '25 / 100 · not a probability', 'Radar weights (uncalibrated)', 'No rule here has a measured edge',
      'different number from the flow agreement index', 'MEDIUM · UNCALIBRATED', 'BULLISH (UNCALIBRATED ≥ 60 / ≤ 40)',
      'Cut-offs UNCALIBRATED: rule score ≥ 65 (≤ 35), or ≥ 55 for a short build-up pattern; band HIGH ≥ 85, MEDIUM ≥ 70; direction ≥ 60 / ≤ 40; PCR votes ≥ 1.20 / ≤ 0.80',
      'wall proximity not scored', 'Δ since 09:15 today']) expect(t).toContain(part);
    expect(t).not.toMatch(/\b(BUY|SELL)\b (CE|PE)/);
  });

  it('Q5: numbers answer; futures, VWAP and previous high/low UNAVAILABLE with reasons', () => {
    const t = T({ q: 'q5' });
    for (const part of ['NIFTY is +60.25 (+0.24%) vs the previous close, between the largest OI strikes 24900 and 25200', '24,960.0 / 25,040.0 / 24,940.0',
      'UNAVAILABLE / UNAVAILABLE / 24,950.25', 'India VIX 11.20', 'context only (D-005)', '31 up / 19 down · 50 quoted', 'NIFTY FUT and basis UNAVAILABLE',
      'Index VWAP UNAVAILABLE (an index has no volume, D-002)']) expect(t).toContain(part);
  });

  it('Reference: radar breakdown collapsed, no strategy card (T-898), paper bot not applicable', () => {
    const html = view({ q: 'ref' });
    // T-898 (audit M25b): was the "Seller view" with the iron condor, targets, stops and a model POP
    expect(html).toMatch(/<details[^>]*>\s*<summary[^>]*>Radar score breakdown \(reference, UNCALIBRATED\)/);
    expect(html).not.toMatch(/<details[^>]*open/);
    const t = text(html);
    expect(t).toContain('Its strategy cards are removed (T-898)');
    expect(t).not.toMatch(/[Ii]ron condor|Model POP|\b(Sell|Buy) \d/);
    expect(t).toContain("MarketMind's ideas are long options only");
    expect(t).toContain('NOT APPLICABLE');
  });

  it('withholds demo / simulated sources during all sessions', () => {
    const demo = { indices: F.q({ ...F.INDICES, source: 'DEMO_REPLAY' }) };
    const closed = T({ data: demo, testStatus: { available: true, market_live: false } });
    expect(closed).not.toContain('DEMO DATA');
    expect(closed).toContain('disabled in the application');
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

// T-608 (user 9 Oct ~18:50): every question is a visible tab, OI 30 / questions 70, nothing scrolls sideways, and
// Liquidity and cost as visuals. SIMULATED fixture payloads only.
describe('T-608 question tabs, compact tables and liquidity visuals', () => {
  const amp = x => x.replace('&', '&amp;');
  it('renders every question as a tab with a short label, the full question in its name, and one selected', () => {
    const html = view({ q: 'q3' });
    expect(html).toMatch(/role="tablist" aria-label="Questions"/);
    const tabs = [...html.matchAll(/<button[^>]*role="tab"[^>]*>[\s\S]*?<\/button>/g)].map(m => m[0]);
    expect(tabs).toHaveLength(QUESTIONS.length);
    for (const [i, x] of QUESTIONS.entries()) {
      expect(tabs[i]).toContain(`data-q="${x.id}"`);
      expect(tabs[i]).toContain(`>${amp(x.short)}</span>`);
      expect(tabs[i]).toContain(x.short === x.title ? `aria-label="${x.title}"` : `aria-label="${amp(x.short)}: ${x.title}"`);
      expect(tabs[i]).toContain(`aria-selected="${x.id === 'q3'}"`);
      expect(tabs[i]).toContain(`tabindex="${x.id === 'q3' ? 0 : -1}"`);
    }
    expect(html).toMatch(/id="mi-question-view" role="tabpanel" aria-labelledby="mi-tab-q3"/);
    expect(html).toContain('data-testid="mi-content-row"');
    expect(html).toContain('data-testid="mi-ladder"');
    expect(html).not.toContain('aria-current="true"');
  });

  it('arrow keys, Home and End move between the tabs and select (wrapping)', () => {
    const tabs = QUESTIONS.map(x => ({ focus: vi.fn(), getAttribute: () => x.id }));
    const press = (key, at) => {
      const select = vi.fn(), preventDefault = vi.fn();
      onTabKey({ key, target: tabs[at], preventDefault, currentTarget: { querySelectorAll: () => tabs } }, select);
      return { picked: select.mock.calls[0]?.[0] ?? null, prevented: preventDefault.mock.calls.length === 1 };
    };
    expect(press('ArrowRight', 0)).toEqual({ picked: 'q2', prevented: true });
    expect(press('ArrowDown', 5)).toEqual({ picked: 'q1', prevented: true });
    expect(press('ArrowLeft', 0)).toEqual({ picked: 'ref', prevented: true });
    expect(press('Home', 3)).toEqual({ picked: 'q1', prevented: true });
    expect(press('End', 1)).toEqual({ picked: 'ref', prevented: true });
    expect(press('Enter', 1)).toEqual({ picked: null, prevented: false });   // Enter and Space stay native button clicks
    expect(tabs[1].focus).toHaveBeenCalled();
  });

  it('OI ladder (T-895): ±10 strikes high to low, markers on the strike axis, spot between its strikes, values in units and lots', () => {
    const html = view();
    const rows = ladderRows(F.OI);
    expect(rows.map(r => r.strike)).toHaveLength(21);
    expect(rows[0].strike).toBe(25500);
    expect(rows.at(-1).strike).toBe(24500);
    expect(rows.filter(r => r.atm).map(r => r.strike)).toEqual([25000]);
    expect(rows.filter(r => r.maxPain).map(r => r.strike)).toEqual([24950]);
    expect(rows.filter(r => r.largest.PE).map(r => r.strike)).toEqual([24900]);
    expect(rows.filter(r => r.largest.CE).map(r => r.strike)).toEqual([25200]);
    expect(rows.filter(r => r.runnerUp.PE).map(r => r.strike)).toEqual([24800]);
    expect(spotPosition(rows, 25010.5)).toBeCloseTo((9 + 0.5 + 39.5 / 50) / 21, 6);   // between 25050 (row 9) and 25000
    expect(spotPosition(rows, 30000)).toBeNull();
    expect(html).toContain('title="24900 · CE 60.00 L (80,000 lots) · PE 95.00 L (1,26,667 lots) · ΔOI CE +1.50 L · PE -0.75 L"');
    expect(html).toMatch(/data-spot-line="true" style="top:[\d.]+%"/);
    expect(text(html)).toContain('spot 25,010.5');
    expect(text(html)).toContain('Largest OI ≠ support or resistance');
    // no OI: one line, never a blank panel
    const gone = view({ data: { oi: { data: null, error: 'HTTP 503', loading: false } } });
    expect(gone).toContain('data-collapsed="true"');
    expect(gone).toContain('data-ladder="collapsed"');
    expect(text(gone)).toContain('OI UNAVAILABLE · HTTP 503');
  });

  it('Q1 and Q2 tables fit: lots and ΔOI merged into fewer columns, units still named', () => {
    const head = html => (html.match(/<thead>[\s\S]*?<\/thead>/)[0].match(/<th[ >]/g) || []).length;
    const q1 = view({ q: 'q1' });
    expect(head(q1)).toBe(5);
    expect(text(q1)).toContain('CE ΔOI (L) CE OI (L · lots) Strike PE OI (L · lots) PE ΔOI (L)');
    const q2 = view({ q: 'q2' });
    expect(head(q2)).toBe(6);   // T-898: the "Dominant writer" column is gone (OI shows no writer)
    expect(text(q2)).toContain('CE OI · ΔOI · lots CE LTP · class Strike PE LTP · class PE OI · ΔOI · lots Strike PCR');
  });

  it('the wide full chain and confluence tables open as drawers (no wide table inside the question panel)', () => {
    expect(DRAWERS.chain.q).toBe('q3');
    expect(DRAWERS.confluence.q).toBe('q4');
    expect(view({ q: 'q3' })).toContain('data-drawer-launcher="chain"');
    expect(view({ q: 'q4' })).toContain('data-drawer-launcher="confluence"');
    expect(requestPlan({ q: 'q4' }).has('confluence')).toBe(false);
    expect(requestPlan({ q: 'q4', drawer: 'confluence' }).has('confluence')).toBe(true);
    expect(text(view({ q: 'q3', drawer: 'chain' }))).toContain('Full option chain');
  });

  it('liquidityChecks: spread % of mid and volume / OI in lots against the risk.yaml limits; misses FAIL, gaps UNAVAILABLE', () => {
    const limits = F.CONTEXT_CONFIG.option_quality;
    const leg = F.CHAIN.strikes[4].CE;
    const ok = liquidityChecks(leg, { lotSize: 75, limits });
    expect(ok.spread).toEqual({ status: 'PASS', value: 0.17, limit: 2 });
    expect(ok.volume).toEqual({ status: 'PASS', value: 42666.67, limit: 100 });
    expect(ok.oi).toEqual({ status: 'PASS', value: 105333.33, limit: 500 });
    expect(ok.verdict).toBe('OK');
    expect(ok.cost).toEqual({ atLtp: 9037.5, atAsk: 9045, askAbove: 7.5 });
    const thin = liquidityChecks({ ...leg, bidprice: 10, askPrice: 11, totalTradedVolume: 75 * 99, openInterest: 75 * 500 }, { lotSize: 75, limits });
    expect([thin.spread.status, thin.volume.status, thin.oi.status, thin.verdict]).toEqual(['FAIL', 'FAIL', 'PASS', 'THIN']);
    const none = liquidityChecks({ lastPrice: 10 }, { lotSize: 75, limits });
    expect(none.spread).toMatchObject({ status: 'UNAVAILABLE', reason: 'no bid/ask in this snapshot' });
    expect(none.volume).toMatchObject({ status: 'UNAVAILABLE', reason: 'volume missing from this snapshot' });
    expect(none.verdict).toBe('NO QUOTE');
    expect(liquidityChecks({ ...leg, bidprice: 0 }, { lotSize: 75, limits }).spread.reason).toBe('no two-sided bid/ask in this snapshot');
    const noLot = liquidityChecks(leg, { lotSize: null, limits });
    expect(noLot.volume.reason).toBe('lot size not reported, so units cannot be converted to lots');
    expect(noLot.cost.atLtp).toBeNull();
    const noLimits = liquidityChecks(leg, { lotSize: 75, limits: null });
    expect(noLimits.spread.reason).toBe('risk.yaml option_quality.max_bid_ask_spread_percent missing');
    expect(noLimits.verdict).toBe('NO QUOTE');   // a missing limit never passes
    expect(liquidityChecks(null, { lotSize: 75, limits })).toBeNull();
  });

  it('LiquidityVisual: bid/ask bar, a chip, meter and age per check, and the cost of one lot as a stacked bar', () => {
    const st = { kind: 'LIVE', label: 'LIVE', age: 30 };
    const limits = F.CONTEXT_CONFIG.option_quality;
    const leg = F.CHAIN.strikes[4].CE;
    const html = renderToStaticMarkup(<LiquidityVisual checks={liquidityChecks(leg, { lotSize: 75, limits })} chainSt={st} oiChange={150000} baselineText="vs previous session" />);
    expect(html).toContain('data-viz="bid-ask"');
    expect(html).toMatch(/aria-label="Bid 120.4, ask 120.6, last 120.5"/);
    expect(html).toMatch(/<b style="left:50(\.\d+)?%" title="last 120.5"/);
    for (const name of ['Spread', 'Volume today', 'Open interest']) expect(html).toMatch(new RegExp(`data-check="${name}" data-status="PASS"`));
    expect(html.match(/role="img" aria-label="(Spread|Volume|Open interest)[^"]*against a (maximum|minimum)/g)).toHaveLength(3);
    expect(html.match(/data-good="true"/g)).toHaveLength(3);
    expect(html).toMatch(/data-seg="ltp" style="width:99\.\d+%"/);
    expect(html).toMatch(/data-seg="ask" style="width:0\.\d+%"/);
    const t = text(html);
    for (const part of ['On this snapshot OK', 'chain LIVE 30 s · Kite-derived', '₹0.20 · 0.17% of mid · ₹15.00/lot', 'limit ≤ 2% · LIVE 30 s',
      '1,05,333 lots · 79.00 L units · Δ +1.50 L vs previous session', '₹9,037.5 (premium × lot 75) · ₹9,045.0 at the ask (+₹7.5)',
      'charges and slippage: UNAVAILABLE (not in the chain payload)']) expect(t).toContain(part);

    const stale = { kind: 'STALE', label: 'STALE', age: 600 };
    const thin = renderToStaticMarkup(<LiquidityVisual checks={liquidityChecks({ ...leg, bidprice: 10, askPrice: 11, totalTradedVolume: 75 * 99 }, { lotSize: 75, limits })} chainSt={stale} baselineText="" />);
    expect(thin).toMatch(/data-check="Spread" data-status="FAIL"/);
    expect(thin).toContain('the Orchestrator gate (risk_gate.py) counts it FAIL; the ideas liquidity card (liquidity.py) calls it THIN');
    expect(text(thin)).toContain('On this snapshot THIN');
    expect(text(thin)).toContain('STALE 10 min');
    expect(text(thin)).toContain('last 120.5 (outside bid/ask)');

    const gap = text(renderToStaticMarkup(<LiquidityVisual checks={liquidityChecks({ lastPrice: 10 }, { lotSize: 75, limits })} chainSt={st} baselineText="" />));
    for (const part of ['On this snapshot NO QUOTE', 'Bid / ask UNAVAILABLE: no depth in this snapshot', 'UNAVAILABLE: no bid/ask in this snapshot',
      'UNAVAILABLE: volume missing from this snapshot', '₹750.0 (premium × lot 75)']) expect(gap).toContain(part);
    expect(text(renderToStaticMarkup(<LiquidityVisual checks={null} />))).toContain('Liquidity UNAVAILABLE: the contract is not in the loaded option chain.');
  });
});


describe('T-773 loading and catalogue lots', () => {
  it('never infers logout from unread or failed provider status', async () => {
    const {providerSessionLabel} = await import('../components/market-insight/lib/labels.js');
    expect(providerSessionLabel(null)).toEqual(['KITE STATUS LOADING', false]);
    expect(providerSessionLabel(null, {error: 'HTTP 503'})).toEqual(['KITE STATUS UNAVAILABLE', false]);
    expect(providerSessionLabel({})).toEqual(['KITE STATUS UNKNOWN', false]);
    expect(providerSessionLabel(F.PROVIDER)).toEqual(['KITE ACTIVE', true]);
    const html = T({q: 'q3', data: {provider: {data: null, loading: true}, chain: {data: null, loading: true}}});
    expect(html).toContain('Loading option chain');
    expect(html).not.toContain('KITE LOGGED OUT');
  });
  it('uses the selected fresh catalogue lot without guessing ambiguous lots', async () => {
    const {lotSizeOf, lotsText} = await import('../components/market-insight/v2/model.js');
    const catalogue = {symbols: {NIFTY: {state: 'FRESH', lot_size: 65}, BANKNIFTY: {state: 'FRESH', lot_size: 30}}};
    expect(lotSizeOf({symbol: 'NIFTY', catalogue})).toBe(65);
    expect(lotsText(6500, lotSizeOf({symbol: 'NIFTY', catalogue}))).toBe('100 lots');
    expect(lotSizeOf({symbol: 'BANKNIFTY', catalogue})).toBe(30);
    expect(lotSizeOf({symbol: 'OTHER', catalogue})).toBeNull();
    expect(lotSizeOf({symbol: 'NIFTY', catalogue: {symbols: {NIFTY: {state: 'FRESH', lot_size: [65, 75]}}}})).toBeNull();
    expect(lotSizeOf({symbol: 'NIFTY', catalogue: {symbols: {NIFTY: {state: 'STALE', lot_size: 65}}}})).toBeNull();
    expect(lotSizeOf({entry: {lot_size: 75}})).toBe(75);
  });
});
