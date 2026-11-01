import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { expiryInfo, previousSessionDay as previousTradingDay, tradingSessions } from '../lib/market-calendar.js';
import { wallsSummary } from '../lib/option-context.js';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import MarketInsightSwitch from '../components/market-insight/MarketInsightSwitch.jsx';
import { InsightScreenView, drawerBody, gridCards, keepCardOrder, optionsScreen } from '../components/market-insight/InsightScreen.jsx';
import { optionsKpis } from '../components/market-insight/options-model.js';
import { ChartDrawer } from '../components/market-insight/parts.jsx';
import { LiquidityVisual } from '../components/market-insight/Questions.jsx';
import OiLadder, { ladderRows, spotPosition } from '../components/market-insight/OiLadder.jsx';
import {
  DRAWERS, QUESTIONS, QUESTION_IDS, liquidity, liquidityChecks, parseDeepLink, pickerContracts, requestPlan,
  toLots, ageText,
} from '../components/market-insight/model.js';
import { TEACH } from '../components/market-insight/teach.js';
import { glossaryEntry, glossaryFor } from '../lib/glossary.js';
import { insightContext } from '../hooks/useMarketInsight';
import { configContext } from './support/config-context.js';
import { DataStateBar, StaleAfterContext } from '../components/market-insight/ui.jsx';
import { insightRelayPath } from '../components/market-insight/lib/relay-paths.js';
import { formatOiLakh } from '../components/market-insight/oi-format.js';
import { istTime } from '../components/market-insight/lib/format.js';
import { FIXTURE_RENDERERS, OptionsPrint, SCREEN_DATA } from './market-insight-screen-fixtures.jsx';
import * as F from './market-insight-fixtures.js';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

// T-392 Market insight, rendered from SIMULATED payloads in the service's shapes. Test data only.
const HERE = path.dirname(fileURLToPath(import.meta.url));
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'")
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/\s+/g, ' ');
const noop = () => {};
const actions = new Proxy({}, { get: () => noop });
const UI = { bandWhy: '', aWhy: false, term: '', tour: 0, learn: false };

function view(over = {}) {
  const { data = {}, ui = {}, renderers = FIXTURE_RENDERERS, ...rest } = over;
  return renderToStaticMarkup(<OptionsPrint symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null} drawer={null}
    now={F.NOW} actions={actions} renderers={renderers} staleAfter={F.CONTEXT_CONFIG.stale_after_seconds} {...rest}
    ui={{ ...UI, ...ui }} data={{ ...SCREEN_DATA, ...data }} />);
}
const T = over => text(view(over));

describe('T-931 Market Insight time display', () => {
  it('formats valid times through the shared IST clock and suppresses invalid source text', () => {
    expect(istTime('2026-10-08T06:11:58Z')).toBe('11:41:58');
    expect(istTime('not-a-time')).toBe('—');
  });
});

describe('T-584 Market insight live feel', () => {
  it('T-1402: before the first OI answer every KPI is loading (final size, "…"), then its value with the payload stamp as its age', () => {
    const loading = optionsKpis({ symbol: 'NIFTY', oiQuery: { data: null, error: '', loading: true } });
    expect(loading.every(k => k.loading && k.value === null)).toBe(true);
    const ready = optionsKpis({ symbol: 'NIFTY', oiQuery: F.q(F.OI), closed: true });
    expect(ready[0]).toMatchObject({ value: '25000', closed: true, asOf: F.OI.timestamp });
  });
});

describe('single Market insight page', () => {
  it('renders the new layout for legacy query strings and never mounts the retired page', () => {
    // T-1227: the page reads through React Query hooks; the app shell (app/layout QueryProvider) provides the client
    const withClient = el => <QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>;
    // T-2449: the page is the research page per symbol; an old option deep link opens its full options detail
    const v2 = renderToStaticMarkup(withClient(<MarketInsightSwitch searchParams={{ mi: 'v1', index: 'BANKNIFTY', q: 'q3' }} />));
    expect(v2).toContain('data-testid="research-page"');
    expect(v2).toContain('data-symbol="BANKNIFTY"');
    expect(v2).toContain('data-testid="research-options-detail"');
    expect(text(v2)).not.toContain('Use the new layout (v2)');
    expect(text(v2)).not.toContain('Back to old page');
    expect(text(v2)).not.toContain('Live ATM ± 2 signals & matrix');
    // owner 30 Oct 23:40: "i want the old tool as before": an index always shows the Options tool first, with no chart on
    // the page (a button opens Charts); a stock shows the research cards only
    const plain = renderToStaticMarkup(withClient(<MarketInsightSwitch searchParams={{}} />));
    expect(plain).toContain('data-testid="research-page"');
    expect(plain).toContain('data-testid="research-options-detail"');
    // T-2428 / T-2507 L: the research cards join the options tool's one grid once it is drawn (t2428-research-first-paint), so
    // the first paint holds them back (no layout shift when the tool's code arrives)
    expect(plain).not.toContain('More about NIFTY 50');
    expect(plain).not.toContain('data-testid="quick-view"');
    const stock = renderToStaticMarkup(withClient(<MarketInsightSwitch searchParams={{ symbol: 'RELIANCE' }} />));
    expect(stock).not.toContain('data-testid="research-options-detail"');
  });

  it('parses the desk deep link and adds a strike outside ATM ±2 to the Q3 picker', () => {
    expect(parseDeepLink({ index: 'banknifty', q: 'Q3', strike: '25200ce' })).toEqual({ index: 'BANKNIFTY', q: 'q3', strike: { strike: 25200, type: 'CE' }, pvo: null });
    expect(parseDeepLink(new URLSearchParams('index=FOO&q=x&strike=abc'))).toEqual({ index: null, q: null, strike: null, pvo: null });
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
    const table = readFileSync(path.resolve(HERE, '../components/market-insight/Questions.jsx'), 'utf8');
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
  // the endpoints that draw a chart (candles or a time series): never requested before their drawer is open
  const CHART_ENDPOINTS = ['smart-oi/trend', 'smart-oi/dates', 'option-chart/candles', 'option-chart/active-strikes',
    'buildup-lab/strikes', 'buildup-lab/timeline', 'buildup-lab/dates', 'price-vs-oi/data', 'price-vs-oi/dates'];
  const chartish = e => CHART_ENDPOINTS.includes(e);

  it('the request plan has no chart endpoint for any question while no drawer is open', () => {
    for (const q of QUESTION_IDS) expect([...requestPlan({ q })].filter(chartish)).toEqual([]);
    expect([...requestPlan({ q: 'q2', drawer: 'lab' })].filter(chartish)).toEqual(['buildup-lab/dates', 'buildup-lab/strikes', 'buildup-lab/timeline']);
    expect([...requestPlan({ q: 'q2', drawer: 'smartOi' })]).toContain('smart-oi/trend');
    expect(Object.keys(DRAWERS)).not.toContain('indexChart');   // T-2507 L: the index chart is Charts' (retired here)
    expect([...requestPlan({ q: 'q3', drawer: 'optionChart' })]).toContain('option-chart/candles');
    // T-1394: every question is a card on the one screen, so the chain (Liquidity card) is read whatever the deep-link question
    expect(requestPlan({ q: 'q1' }).has('market/option-chain')).toBe(true);
    expect(requestPlan({ q: 'q1' }).has('signals/decision')).toBe(true);
    expect(requestPlan({ q: 'q3' }).has('market/option-chain')).toBe(true);
  });

  it('self-fetching chart panels are never created while their drawer is closed', () => {
    const spies = Object.fromEntries(Object.keys(FIXTURE_RENDERERS).map(k => [k, vi.fn(FIXTURE_RENDERERS[k])]));
    for (const q of QUESTION_IDS) view({ q, renderers: spies });
    for (const k of ['lab', 'smartOi', 'pvo', 'optionChart']) expect(spies[k]).not.toHaveBeenCalled();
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
    expect(q1).not.toContain('data-drawer-launcher="oiTable"');   // T-2507 L: one strike table, in the Positions by strike drawer
    expect(q1.slice(q1.indexOf('data-card="ladder"'), q1.indexOf('data-card="change"'))).toContain('CE OI (L · lots)');
    expect(renderToStaticMarkup(<OiLadder ctx={{ symbol: 'NIFTY', data: SCREEN_DATA, frozen: { frozen: false }, lotSize: 75, baselineText: 'vs previous session', session: F.OPEN, now: F.NOW, staleAfter: 180 }} />))
      .toContain('data-atm="true"');
    expect(view({ q: 'q1', drawer: 'oi' })).toMatch(/aria-label="NIFTY intraday OI timeline"/);
    const css = readFileSync(path.resolve(HERE, '../components/market-insight/InsightScreen.module.css'), 'utf8');
    expect(css).toMatch(/\.ladderBody\s*\{\s*flex:\s*1 1 0;\s*\}/);   // the 21 rows share the column height
  });

  it('T-1402: the one-layout template: KPI strip and card grid (the question tabs became cards)', () => {
    const page = renderToStaticMarkup(<InsightScreenView symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null} drawer={null}
      now={F.NOW} actions={actions} renderers={FIXTURE_RENDERERS} staleAfter={180} ui={UI} data={SCREEN_DATA} />);
    expect(page).toContain('data-ui-page="Options · NIFTY"');
    expect(page).toMatch(/data-kpi="atm"[\s\S]*data-kpi="straddle"/);
    expect(page).not.toContain('data-kpi="share"');   // T-2507: "OI share" repeated puts vs calls
    const html = view();
    for (const q of ['q1', 'q2', 'q3']) expect(html).toContain(`data-question="${q}"`);
    expect(html).not.toContain('data-question="ref"');   // T-2507: Rules and reference open as a drawer, not a card
    expect(view({ drawer: 'rules' })).toContain('data-question="ref"');
    expect(html).toContain('±10 strikes around the price');
  });

  it('a closed drawer never calls its render function', () => {
    const body = vi.fn(() => <div>chart</div>);
    expect(renderToStaticMarkup(<ChartDrawer id="optionChart" open={false} onClose={noop}>{body}</ChartDrawer>)).toBe('');
    expect(body).not.toHaveBeenCalled();
    expect(text(renderToStaticMarkup(<ChartDrawer id="optionChart" open onClose={noop}>{body}</ChartDrawer>))).toMatch(/Reference only\. Kite-derived\.\s*Close · Esc/);   // T-1666: the app's one drawer head
    expect(body).toHaveBeenCalledTimes(1);
    expect(Object.keys(DRAWERS).map(id => drawerBody(id, { symbol: 'NIFTY', symbols: ['NIFTY'], data: {}, renderers: FIXTURE_RENDERERS, actions, strike: null }, null) !== undefined)).not.toContain(false);
  });
});

describe('one shared stale limit, read from config (never hard-coded)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('T-1866: a failed config read says what freshness rule is missing in plain words', () => {
    const html = T({ data: { config: { data: null, loading: false, error: 'fixture failure' } } });
    expect(html).toContain('Could not load the quote freshness limit; ages are still shown, and no data is labelled live.');
    expect(html).not.toContain('STALE LIMIT NOT LOADED');
  });

  it('T-1868: config problems have a readable singular count', () => {
    const config = F.q({ ...F.CONTEXT_CONFIG, problems: ['fixture setting issue'] });
    const html = T({ data: { config } });
    expect(html).toContain('Some settings need attention (1 issue).');
  });

  it('the Insight context is the insight block of the Orchestrator config/context answer (T-1208: no web parser)', async () => {
    const real = configContext();
    const body = over => new Response(JSON.stringify({ ...real, ...over }), { status: 200, headers: { 'content-type': 'application/json' } });
    vi.stubGlobal('fetch', vi.fn(async () => body({})));
    expect(await insightContext()).toEqual(real.insight);
    expect(real.insight.stale_source).toMatch(/market_context\.yaml/);
    expect(real.insight.session_days).toMatchObject({ '2026-10-20': 'HOLIDAY', '2026-11-08': 'OPEN' });   // T-1652: the reader's answers
    expect(real.insight.schedule).toMatchObject({ index_frozen: ['15:15', '15:35'], fo_continuous: ['09:15', '15:40'], expiry_instant: '15:30' });
    vi.stubGlobal('fetch', vi.fn(async () => body({ insight: null })));
    await expect(insightContext()).rejects.toThrow('Insight context unreadable');
  });

  it('the band and every panel use the provided limit; without it nothing is called LIVE', () => {
    const at = Date.parse(F.OI.timestamp);
    const band = over => T({ now: at + 90000, ...over });
    // T-895: each card's freshness chip is a glyph + word + age; the state's own wording stays in the chip's title
    // T-1524: 90 s is "1 min" (whole minutes floored, the one age rule); it was rounded up to 2 min
    expect(band({ staleAfter: 180 })).toMatch(/● LIVE 1 min/);
    expect(band({ staleAfter: 60 })).toMatch(/⏸ STALE 1 min/);
    expect(view({ now: at + 90000, staleAfter: 60 })).toContain('title="Stale (2 min old)');   // labels.js still rounds (T-1524 follow-up, Insight)
    const unknown = band({ staleAfter: null });
    expect(unknown).toMatch(/\? UNCHECKED 1 min/);
    expect(view({ now: at + 90000, staleAfter: null })).toContain('stale limit not loaded');
    expect(unknown).not.toMatch(/LIVE 1 min/);
    const bar = st => text(renderToStaticMarkup(<StaleAfterContext.Provider value={st}><DataStateBar data={F.OI} loading={false} session={F.OPEN} now={at + 90000} /></StaleAfterContext.Provider>));
    expect(bar(180)).toContain('Live');
    expect(bar(60)).toContain('Stale');
    expect(bar(null)).toContain('Age 90 s (stale limit not loaded)');
  });

  it('no v2 source file writes a stale limit of its own', () => {
    const dir = path.resolve(HERE, '../components/market-insight');
    for (const f of readdirSync(dir).filter(n => /\.(js|jsx)$/.test(n))) {
      const src = readFileSync(path.join(dir, f), 'utf8');
      expect(src, f).not.toMatch(/STALE_AFTER_SECONDS/);
      expect(src, f).not.toMatch(/stale_?after\w*\s*[:=]\s*\d/i);
    }
  });

  it('the Insight relay allow-list is unchanged: the context is no relay path', () => {
    expect(insightRelayPath(['context'])).toBeNull();
  });
});

describe('expiry with the holiday shift, from the exchange calendar', () => {
  const H = F.CONTEXT_CONFIG.session_days;   // T-1652: the server schedule reader's day answers (session_days.json)
  it('moves a series to the previous trading day when the next day is a holiday (Mon 19 Oct, 20 Oct holiday)', () => {
    const e = expiryInfo({ expiry: '2026-10-19', today: '2026-10-14', sessionDays: H });
    expect(e).toMatchObject({ label: 'Mon 19 Oct', shift: { holiday: '2026-10-20', label: 'Tue 20 Oct' }, sessionsLeft: 4, isExpiryDay: false });
    expect(expiryInfo({ expiry: '2026-10-13', today: '2026-10-08', sessionDays: H })).toMatchObject({ label: 'Tue 13 Oct', shift: null, sessionsLeft: 4 });
    expect(expiryInfo({ expiry: '2027-01-05', today: '2026-12-30', sessionDays: H })).toMatchObject({ sessionsLeft: null, holidaysKnown: false });
    expect(expiryInfo({ expiry: null }).known).toBe(false);
    expect(tradingSessions('2026-10-01', '2026-10-06', H)).toBe(3);         // 2 Oct holiday, weekend skipped
    expect(previousTradingDay('2026-10-05', H)).toBe('2026-10-01');
  });

  // T-1652: Diwali Muhurat Sun 8 Nov 2026 (NSE/FAOP/76940) is a session in the reader's answers; Sat 7 Nov is not.
  // Old behaviour: a weekday rule here skipped every Sunday, so Mon 9 Nov's previous session was Fri 6 Nov and the
  // sessions-left count from Sat 7 Nov to Mon 9 Nov missed the Muhurat session.
  it('counts the Muhurat Sunday as a session and shifts the 9 Nov series for the 10 Nov holiday', () => {
    expect(H['2026-11-08']).toBe('OPEN');
    expect(previousTradingDay('2026-11-09', H)).toBe('2026-11-08');
    expect(previousTradingDay('2026-11-08', H)).toBe('2026-11-06');
    expect(tradingSessions('2026-11-07', '2026-11-09', H)).toBe(2);         // Sun 8 (Muhurat) + Mon 9
    expect(expiryInfo({ expiry: '2026-11-09', today: '2026-11-07', sessionDays: H })).toMatchObject({
      label: 'Mon 9 Nov', shift: { holiday: '2026-11-10', label: 'Tue 10 Nov' }, sessionsLeft: 2, isExpiryDay: false });
    expect(expiryInfo({ expiry: '2026-11-09', today: '2026-11-08', sessionDays: H })).toMatchObject({ sessionsLeft: 2 });
    expect(expiryInfo({ expiry: '2026-11-09', today: '2026-11-09', sessionDays: H })).toMatchObject({ sessionsLeft: 1, isExpiryDay: true });
    // a Sunday next to an expiry is a weekend, never a holiday shift
    expect(expiryInfo({ expiry: '2026-11-06', today: '2026-11-02', sessionDays: H }).shift).toBeNull();
    // a day the reader does not cover is unknown, never guessed from the weekday
    expect(previousTradingDay('2027-01-04', H)).toBeNull();
    expect(tradingSessions('2026-12-30', '2027-01-05', H)).toBeNull();
  });

  it('the band and Q3 show the shifted date, the holiday and the sessions left', () => {
    const data = { oi: F.q({ ...F.OI, expiry: '2026-10-19' }), session: F.q({ ...F.OPEN, current_date_ist: '2026-10-14' }) };
    const t = T({ data });   // T-1402: the band's expiry card is the "At the money" KPI's drawer
    expect(t).toContain('Expiry Mon 19 Oct');
    expect(t).toContain('Holiday shift: Tue 20 Oct is an exchange holiday');
    expect(t).toContain('4 trading sessions incl. today');
    expect(t).toContain('because Tue 20 Oct is an exchange holiday (core/config/session_days.json)');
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
    const q2 = all.slice(all.indexOf('Who is building positions?'), all.indexOf('What this means'));   // the Q2 card only
    // T-898 (audit M18): was 'Build-up near the money · ATM ±2 · vs previous session (06 Oct)'; the classes are since 09:15 today
    expect(q2).toContain('Build-up near the money · ATM ±2 · since 09:15 today');
    expect(q2).not.toContain('vs previous session');
  });
});

describe('spot frozen from 15:15', () => {
  const frozen = { session: F.q({ ...F.OPEN, index_frozen: true, current_time_ist: '15:20:00', current_date_ist: '2026-10-07' }) };
  it('spot-based values and the futures proxy are explained in plain words while the spot is frozen', () => {
    const t = T({ data: frozen });
    expect(t).toContain('SPOT FROZEN');
    // T-2507 audit M4: the one closing-auction note (lib/session-phase.js), then this page's expiry fact
    expect(t).toContain('Closing auction 15:15–15:35: index and stock prices are frozen, not live. Options trade to 15:40. Spot-based values are not available in this window. The expiring series settles on the 15:30 index close.');
    expect(t).toContain('NIFTY futures are not available as a live proxy in the Insight feed.');
    expect(t).not.toContain('FROZEN 25,010.5');                            // T-1402: the spot is the Market panel's
    expect(t).toContain('distance not available (spot frozen)');             // largest-OI distances (KPI drawers)
    expect(t).toContain('distance n/a');                                   // max pain distance
    expect(T({ q: 'q3', data: frozen })).toContain('The volatility chart is unavailable while index prices are frozen.');
    expect(T({ q: 'q1', data: frozen })).toContain('n/a (spot frozen)');   // T-895: Q1 facts, distance from spot
    expect(wallsSummary(F.OI, { spot: 25010.5, frozen: true }).call.distance).toBeNull();
  });
});

describe('context band and questions', () => {
  it('T-2507 (design 8.2): five KPIs and the cards in plain words; the expiry, PCR windows and max pain are in the drawers', () => {
    const html = view({});
    const t = text(html);
    // T-895 / T-1402: the band became the KPIs (+ their drawers); T-2507: "OI share" and the Max pain card are gone (max
    // pain is the ladder's ◇ marker, explained in its drawer), the near-the-money counts are plain-word signals
    for (const part of ['Nearest strike', 'Expiry Tue 13 Oct', 'Most put positions at', 'Most call positions at', 'Puts vs calls · near price',
      'Expected move by expiry', 'Positions by strike', 'Change in positions today', 'Near-price signals', 'What this means', 'Easy to trade?', 'Find a contract',
      '1.13 puts per call over the ATM ±2 strikes corridor; 1.12 over the recorded ATM ±20 window', 'Put 24900', 'Call 25200', 'WEAK',
      'Max pain 24950', 'descriptive', 'since 09:15 today', 'Kite-derived']) expect(t).toContain(part);
    for (const gone of ['OI share', 'ATM straddle', 'At the money', 'Rules · Reference', 'Liquidity and cost', 'Near-the-money signals'])
      expect(html).not.toContain(`<h3>${gone}</h3>`);
    expect(html).not.toMatch(/data-kpi="share"|data-card="pain"|data-card="move"|data-card="ref"|data-card="tools"/);
    expect(html).toMatch(/title="[^"]*: 1 \(25050\)"/);   // the change card's glyph counts name their strikes
    expect(t).not.toContain('Flow agreement · data');
    // the near-price signals in lib/option-context's words: calls bought at 24,950 and 25,000, written at 25,050
    const signals = html.slice(html.indexOf('data-testid="near-price"'), html.indexOf('</ul>', html.indexOf('data-testid="near-price"')));
    expect(text(signals)).toContain('Calls being written at 25,050');
    expect(text(signals)).toContain('Calls being bought at 24,950, 25,000');
    expect(signals).not.toMatch(/build-?up|\bOI\b|\bATM\b/i);
  });

  it('closed: the chip names the payload stamp, never a constant close time (T-895, audit P3)', () => {
    const t = T({ data: { session: F.q({ ...F.CLOSED, current_date_ist: '2026-10-07' }) }, now: Date.parse('2026-10-07T18:05:00+05:30') });
    expect(t).toContain('◷ CLOSED · as of 10:04');
    expect(t).not.toContain('closed · 15:30');
  });

  it('T-1402: each reading\'s "why" is in its KPI drawer (one drawer at a time, the template\'s)', () => {
    expect(T({})).toContain('Two windows, two numbers; neither is a signal');
  });

  it('Q1 (T-895): facts (largest OI per side with distance and WEAK, max pain, range), ΔOI by strike, PCR per window; the strike table in its drawer', () => {
    const html = view({ q: 'q1' });
    const t = text(html);
    for (const part of ['Where is open interest concentrated?', 'Put OI max 24900 95.00 L · −110 pts', 'Call OI max 25200 WEAK 81.00 L · +190 pts',
      'Max pain 24950 descriptive only', 'Between them 300 pts', 'ΔOI by strike', 'PCR (OI) by window', '±2', '1.13', '±5', '0.94', '±20', '1.12',
      'band: not yet tested on past data', 'Δ vs previous session (06 Oct)', 'no evidence', 'Positions over time']) expect(t).toContain(part);
    expect(html).toContain('title="Largest call OI 25200: 81.00 L units (1,08,000 lots), runner-up 25100, margin 6.1% (WEAK)"');
    expect(html).toContain('title="25100 · ΔOI CE +4.10 L · PE -0.60 L"');      // ΔOI per strike on hover
    expect(html.match(/data-viz="doi-bars"/g)).toHaveLength(1);   // Q1 once (the "What this means" card's more)
    expect(t.slice(t.indexOf('Where is open interest concentrated?'), t.indexOf('Max pain', t.indexOf('Where is open interest concentrated?')))).not.toMatch(/straddle|Movement through the day/i);   // M30
    const table = T({ q: 'q1' });   // T-2507 L: the strike table is the Positions by strike card's drawer
    for (const part of ['CE OI (L · lots)', '1,05,333 lots', '95.00', 'Lots = units ÷ 75', 'max pain']) expect(table).toContain(part);
    expect(toLots(7900000, 75)).toBe(105333);
    expect(toLots(7900000, null)).toBeNull();
    expect([ageText({ age: 42 }), ageText({ age: 600 }), ageText({ age: 30734 })]).toEqual(['42 s', '10 min', '8 h 32 min']);
  });

  it('Q2 (T-895): build-up grid with a glyph and a word per cell, counts as glyphs, share of open OI as a bar', () => {
    const html = view({ q: 'q2' });
    const t = text(html);
    // T-898 (audit M6a / M7a): was 'BALANCED OI' (dominant writer) and '52.8% PE : 47.2% CE' (writer pressure); OI shows no writer
    for (const part of ['Who is building positions?', 'calls 2 long buildup (24950, 25000), 1 short buildup (25050)', 'Strike PCR', 'Share of open OI',
      'calls 47.2 % · puts 52.8 %', 'ATM strike PCR 1.11', 'consistent with, not proof of, who traded', '▼ Short buildup', '◇ Short covering',
      '□ Unclassified', '◆ long build-up ▼ short build-up ◇ short covering △ long unwinding □ unclassified', 'Window 09:15 since 09:15 today']) expect(t).toContain(part);
    expect(html.match(/data-cell="(CE|PE)"/g)).toHaveLength(6);
    expect(t.slice(t.indexOf('Who is building positions?'), t.indexOf('What this means'))).not.toContain('40 / 100');   // the flow index sits in Reference
    expect(t).not.toMatch(/[Ww]riter pressure|[Dd]ominant writer|[Dd]ominant side/);
  });

  it('Q3: bid/ask from depth, spread in ₹, ₹/lot and % against the config limit, lots, cost of 1 lot', () => {
    const t = T({ q: 'q3' });
    for (const part of ['Is it liquid, and what does it cost?', 'Liquidity and cost · 25000 CE', '25000 CE · ATM', '25100 PE', 'Quotes · ATM ±2', 'bid 120.4', 'ask 120.6', '₹0.20 · 0.17% of mid · ₹15.00/lot', 'limit ≤ 2%',
      '42,667 lots · 32.00 L units', 'limit ≥ 100 lots', 'limit ≥ 500 lots', '₹9,037.5 (premium × lot 75)', 'model IV (spot, no dividend) ⓘ', '◆ MODEL',
      'risk settings: option quality (not yet confirmed from an official source)', 'Contract 25000 CE', 'Premium 120.5', 'Spread 0.17% ₹0.20 · ₹15.00/lot', '1 lot ₹9,038 premium × 75',
      '11.8% at ATM 25000', 'Full option chain', 'Price vs positions', 'Option chart']) expect(t).toContain(part);
    // T-895 (audit M37, M15, B.5): no IV percentile promise, no "largest OI beyond the strike" line, no UNAVAILABLE delta/theta row
    expect(t).not.toMatch(/percentile|in the way|above the strike|Delta \/ theta/);
    expect(liquidity({ lastPrice: 10 }, { lotSize: 75, maxSpreadPct: 2 }).spread).toBeNull();
  });

  it('Rules · Reference (T-895, was Q4): rule readings unvalidated, rule agreement index under its own name, scores and cut-offs uncalibrated', () => {
    const html = view({ q: 'ref', drawer: 'rules' });   // T-2507: a drawer (Find a contract card), not a card
    const t = text(html);
    expect(text(view({ q: 'q4', drawer: 'rules' }))).toBe(t);                     // old deep links land on Reference
    // T-898 (audit M25b): was 'Rule match (unvalidated): BUY CE 25000'
    for (const part of ['What do the rules read? Reference', 'CE long build-up pattern', 'No rule met', 'Agreement 25 / 100 not a probability',
      'Rules met 2 / 3 not yet confirmed from an official source', 'Confluence 62.5 not yet tested on past data', 'score leans bullish · not yet tested on past data', 'Direction ≥ 60 / ≤ 40', 'Window 09:15', 'Radar weights (uncalibrated)',
      'No rule here has a measured edge', 'different number from the flow agreement index', 'MEDIUM · not yet tested on past data',
      'Cut-offs not yet tested on past data: rule score ≥ 65 (≤ 35), or ≥ 55 for a short build-up pattern; band HIGH ≥ 85, MEDIUM ≥ 70; direction ≥ 60 / ≤ 40; PCR votes ≥ 1.20 / ≤ 0.80',
      'wall proximity not scored', 'Δ since 09:15 today', 'Flow agreement index 40 / 100: not a probability']) expect(t).toContain(part);
    expect(html).toContain('title="Rule match (unvalidated): pattern: call-side confluence 72 (not yet tested on past data) · 25000 CE long build-up · Strike score 72; Consistent with call buying; option above its OTT"');
    expect(t).not.toMatch(/\b(BUY|SELL)\b (CE|PE)/);
  });

  it('Reference: radar breakdown collapsed, no strategy card (T-898), paper bot not applicable', () => {
    const html = view({ q: 'ref', drawer: 'rules' });
    // T-898 (audit M25b): was the "Seller view" with the iron condor, targets, stops and a model POP
    expect(html).toMatch(/<details[^>]*>\s*<summary[^>]*>Radar score breakdown \(reference, not yet tested on past data\)/);
    expect(html).toMatch(/<details[^>]*>\s*<summary[^>]*>OI-change premium flow \(not yet tested on past data\)/);   // T-895: the flow moved here
    expect(html).not.toMatch(/<details[^>]* open/);
    const t = text(html);
    expect(t).toContain('No strategy suggestion is shown here.');
    expect(t).not.toMatch(/T-895|T-898/);
    expect(t).not.toMatch(/[Ii]ron condor|Model POP|\b(Sell|Buy) \d/);
    expect(t).toContain("MarketMind's ideas are long options only");
    expect(t).not.toMatch(/Smart trade bot|paper trading/i);   // T-895: the paper-bot fold is removed (R-107)
  });

  it('withholds demo / simulated sources during all sessions', () => {
    const demo = { oi: F.q({ ...F.OI, source: 'DEMO_REPLAY' }) };   // T-1402: the page's source is its OI read
    const closed = T({ data: demo, testStatus: { available: true, market_live: false } });
    expect(closed).not.toContain('DEMO DATA');
    expect(closed).toContain('disabled in the application');
    const live = T({ data: demo, testStatus: { available: false, market_live: true, reason: 'MARKET_SESSION_LIVE' } });
    expect(live).toContain('No live data');
    expect(live).not.toContain('DEMO DATA');
    expect(T({ data: demo })).toContain('No live data');   // no status: fails closed
    expect(T({})).not.toContain('DEMO DATA');
    expect(T({})).not.toContain('No live data');
  });
});

describe('teaching layer', () => {
  it('every term used by a question exists in the glossary', () => {
    for (const t of Object.values(TEACH)) for (const term of t.terms) expect(glossaryEntry(term), term).toBeTruthy();
  });

  it('Learn mode adds the Learn line; why these readings; glossary card', () => {
    expect(T({ q: 'q2' })).not.toContain('Learn: Short build-up');
    expect(T({ q: 'q2', ui: { learn: true } })).toContain('Learn: Short build-up is the price down with open positions up: it fits new selling, but does not prove who traded');
    expect(T({ q: 'q1', ui: { aWhy: true } })).toContain('the most crowded strike on each side is shown with its runner-up');
    expect(T({ ui: { term: 'pcr' } })).toContain('A high number can mean put selling or put buying for protection, so no level is a signal.');   // T-2551: plain words
  });

  it('teaches no threshold as a signal and no support/resistance claim', () => {
    const all = [...glossaryFor('options').map(g => g.text), ...Object.values(TEACH).flatMap(t => [t.why, t.learn])].join(' ');
    expect(all).not.toMatch(/\b(0\.7|1\.2|1\.0)\b|bullish above|bearish below|price will/i);
    expect(all.replace(/No evidence it acts as support or resistance/g, '')).not.toMatch(/acts as (support|resistance)/i);
    expect(glossaryEntry('maxpain').text).toMatch(/summed intrinsic value/);
  });
});

// T-608 (user 9 Oct ~18:50): every question is a visible tab, OI 30 / questions 70, nothing scrolls sideways, and
// Liquidity and cost as visuals. SIMULATED fixture payloads only.
describe('T-608 question tabs, compact tables and liquidity visuals', () => {
  it('T-1402: every question is a card of the grid, its view once on the page, beside the OI ladder', () => {
    const html = view({ q: 'q3' });
    for (const x of QUESTIONS.filter(q => q.id !== 'ref')) expect([...html.matchAll(new RegExp(`data-question="${x.id}"`, 'g'))]).toHaveLength(1);
    expect(html).not.toContain('data-question="ref"');   // T-2507: Rules and reference are a drawer
    expect(html).toContain('data-testid="mi-ladder"');
  });

  // T-1402: the question tablist and its arrow-key handler are retired with the tabs (the questions are cards).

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
    expect(html).toContain('title="spot 25,010.5 (the price itself is in the Market panel)"');
    expect(text(html)).toContain('Largest OI ≠ support or resistance');
    // no OI: the reason inside the ladder's own column, never a blank panel and never a re-flowed page (T-1145)
    const gone = view({ data: { oi: { data: null, error: 'HTTP 503', loading: false } } });
    expect(gone).toContain('data-ui="error-state"');
    expect(gone).not.toMatch(/data-ladder=|data-collapsed=/);
    expect(text(gone)).toContain('Could not read option positions');
    // T-1402 / T-2561: while the OI read is pending the KPIs say "…" and every card shows its title and loading state
    // (t2561-options-loading-cards.test.jsx)
    const pending = optionsScreen({ symbol: 'NIFTY', symbols: ['NIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', ui: UI, now: F.NOW, actions,
      renderers: FIXTURE_RENDERERS, data: { ...SCREEN_DATA, oi: { data: null, error: '', loading: true } } });
    expect(pending.cards.map(c => c.id)).toEqual(['ladder', 'change', 'signals', 'means', 'liquidity', 'find']);
    expect(pending.kpis.every(k => k.loading)).toBe(true);
    // once placed (an index switch reloads the reads), the grid stays
    expect(optionsScreen({ symbol: 'NIFTY', symbols: ['NIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', ui: UI, now: F.NOW, actions, placed: true,
      renderers: FIXTURE_RENDERERS, data: { ...SCREEN_DATA, oi: { data: null, error: '', loading: true } } }).cards.length).toBeGreaterThan(0);
  });

  // T-2582 (T-2577 made the whole grid wait 3-4 s for the ATM ±2 read in a session; e2e t1439 ladder at 2080 ms): the
  // grid is placed on the OI answer; the Change in positions and Near-price signals cards hold their answer's box (5 mirror
  // rows, 4 signal lines) with the shared skeleton and its status, and the answer (or a failure) fills the same box.
  const screenWith = atm => optionsScreen({ symbol: 'NIFTY', symbols: ['NIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', ui: UI, now: F.NOW, actions,
    renderers: FIXTURE_RENDERERS, data: { ...SCREEN_DATA, atm } });
  const ATM_PENDING = { data: null, error: '', loading: true };
  const cardHtml = (screen, id) => renderToStaticMarkup(<>{screen.cards.find(c => c.id === id).body}</>);
  const reserved = html => ({ rows: html.match(/data-reserved-rows="(\d+)"/)?.[1], lines: html.match(/data-reserved-lines="(\d+)"/)?.[1] });
  const skeletons = html => (html.match(/data-ui="loading"[\s\S]*?<\/div>/)?.[0].match(/aria-hidden="true"/g) || []).length;

  it('T-2582: the grid is placed once OI has answered while the ATM ±2 read is still pending', () => {
    expect(screenWith(ATM_PENDING).cards.map(c => c.id)).toEqual(expect.arrayContaining(['ladder', 'change', 'signals', 'means', 'liquidity', 'find']));
  });

  it('T-2582: while ATM ±2 is pending the two ATM cards show the shared skeleton in their reserved boxes, with a status', () => {
    const pending = screenWith(ATM_PENDING);
    const change = cardHtml(pending, 'change'), signals = cardHtml(pending, 'signals');
    for (const html of [change, signals]) {
      expect(html).toContain('role="status"');
      expect(text(html)).toContain('Loading the ATM ±2 rows for NIFTY…');
    }
    expect(skeletons(change)).toBe(5);
    expect(skeletons(signals)).toBe(4);
    expect(reserved(change)).toEqual({ rows: '5', lines: undefined });
    expect(reserved(signals)).toEqual({ rows: undefined, lines: '4' });
  });

  it('T-2582: the ATM answer, or a failed one, fills the same reserved rows and lines (no skeleton left)', () => {
    const loaded = screenWith(SCREEN_DATA.atm);
    const change = cardHtml(loaded, 'change'), signals = cardHtml(loaded, 'signals');
    expect(reserved(change).rows).toBe('5');
    expect(reserved(signals).lines).toBe('4');
    expect(change).not.toContain('data-ui="loading"');
    expect(signals).not.toContain('data-ui="loading"');
    expect((change.match(/data-strike="/g) || []).length).toBeGreaterThan(0);
    expect((signals.match(/<li /g) || []).length).toBeLessThanOrEqual(4);
    const failed = screenWith({ data: null, error: 'HTTP 503', loading: false });
    const fChange = cardHtml(failed, 'change'), fSignals = cardHtml(failed, 'signals');
    expect(reserved(fChange).rows).toBe('5');
    expect(reserved(fSignals).lines).toBe('4');
    expect(text(fChange)).toContain('Could not read near-price option rows');
    expect(text(fSignals)).toContain('Could not read near-price option rows');
  });

  it('Q1 and Q2 tables fit: lots and ΔOI merged into fewer columns, units still named', () => {
    const head = html => (html.match(/<thead>[\s\S]*?<\/thead>/)[0].match(/<th[ >]/g) || []).length;
    const q1 = view({ q: 'q1' });   // T-2507 L: the strike table is the Positions by strike card's drawer
    const drawerHtml = q1.slice(q1.indexOf('data-card="ladder"'));
    expect(head(drawerHtml)).toBe(5);
    expect(text(drawerHtml)).toContain('CE ΔOI (L) CE OI (L · lots) Strike PE OI (L · lots) PE ΔOI (L)');
    const q2all = view({ q: 'q2' });
    const q2 = q2all.slice(q2all.indexOf('data-question="q2"'));   // the Q2 card (the ladder's strike table comes first on the page)
    expect(head(q2)).toBe(4);   // T-895: CE class, strike, PE class, strike PCR (OI, ΔOI, LTP in each cell's tooltip)
    expect(text(q2)).toContain('CE Strike PE Strike PCR');
    expect(q2).toMatch(/title="25050 PE: OI 79.00 L \(1,05,333 lots\), ΔOI \+1.50 L, LTP ₹120.5/);
  });

  it('the wide full chain and confluence tables open as drawers (no wide table inside the question panel)', () => {
    expect(DRAWERS.chain.q).toBe('q3');
    expect(DRAWERS.confluence.q).toBe('ref');
    expect(view({ q: 'q3' })).toContain('data-drawer-launcher="chain"');
    expect(view({ q: 'ref' })).toContain('data-drawer-launcher="confluence"');
    expect(requestPlan({ q: 'ref' }).has('confluence')).toBe(false);
    expect(requestPlan({ q: 'ref', drawer: 'confluence' }).has('confluence')).toBe(true);
    expect(requestPlan({ q: 'q4' })).toEqual(requestPlan({ q: 'ref' }));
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
    expect(html).toContain('title="Δ +1.50 L vs previous session"');   // T-895: the ΔOI window in the tooltip
    expect(html).toMatch(/aria-label="Bid 120.4, ask 120.6, last 120.5"/);
    expect(html).toMatch(/<b style="left:50(\.\d+)?%" title="last 120.5"/);
    for (const name of ['Spread', 'Volume today', 'Open interest']) expect(html).toMatch(new RegExp(`data-check="${name}" data-status="PASS"`));
    expect(html.match(/role="img" aria-label="(Spread|Volume|Open interest)[^"]*against a (maximum|minimum)/g)).toHaveLength(3);
    expect(html.match(/data-good="true"/g)).toHaveLength(3);
    expect(html).toMatch(/data-seg="ltp" style="width:99\.\d+%"/);
    expect(html).toMatch(/data-seg="ask" style="width:0\.\d+%"/);
    const t = text(html);
    for (const part of ['On this snapshot OK', 'chain LIVE 30 s · Kite-derived', '₹0.20 · 0.17% of mid · ₹15.00/lot', 'limit ≤ 2% · LIVE 30 s',
      '1,05,333 lots · 79.00 L units · Δ +1.50 L', '₹9,037.5 (premium × lot 75) · ₹9,045.0 at the ask (+₹7.5)',
      'Charges and slippage are not included in this snapshot']) expect(t).toContain(part);

    const stale = { kind: 'STALE', label: 'STALE', age: 600 };
    const thin = renderToStaticMarkup(<LiquidityVisual checks={liquidityChecks({ ...leg, bidprice: 10, askPrice: 11, totalTradedVolume: 75 * 99 }, { lotSize: 75, limits })} chainSt={stale} baselineText="" />);
    expect(thin).toMatch(/data-check="Spread" data-status="FAIL"/);
    expect(thin).toContain('the ideas service gate (risk_gate.py) counts it FAIL; the ideas liquidity card (liquidity.py) calls it THIN');
    expect(text(thin)).toContain('On this snapshot THIN');
    expect(text(thin)).toContain('STALE 10 min');
    expect(text(thin)).toContain('last 120.5 (outside bid/ask)');

    const gap = text(renderToStaticMarkup(<LiquidityVisual checks={liquidityChecks({ lastPrice: 10 }, { lotSize: 75, limits })} chainSt={st} baselineText="" />));
    for (const part of ['On this snapshot NO QUOTE', 'Bid and ask are not available: no depth in this snapshot', 'Not available: no bid/ask in this snapshot',
      'Not available: volume missing from this snapshot', '₹750.0 (premium × lot 75)']) expect(gap).toContain(part);
    expect(text(renderToStaticMarkup(<LiquidityVisual checks={null} />))).toContain('Liquidity details are not available: this contract is missing from the loaded option chain.');
  });
});


describe('T-773 loading and catalogue lots', () => {
  it('never infers logout from unread provider status; the page repeats no Kite or session chip (T-1141)', async () => {
    const html = T({q: 'q3', data: {provider: {data: null, loading: true}, chain: {data: null, loading: true}}});
    expect(html).toContain('Loading option chain');
    expect(html).not.toContain('KITE LOGGED OUT');
    expect(html).not.toMatch(/KITE (ACTIVE|STATUS)|market-insight-kite-status| IST</);
  });
  it('uses the selected fresh catalogue lot without guessing ambiguous lots', async () => {
    const {lotSizeOf, lotsText} = await import('../components/market-insight/model.js');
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

// T-2507 L (owner 31 Oct: a wall of 11 tool buttons, two index-pair switches, jargon and repeated figures on the faces, and
// the research cards in a second grid under the options grid). Fails on the old code: the Find a contract card drew every
// drawer as a button plus "Index pair" / "Context index" switches, What this means repeated the KPI strikes and opened
// the Q1 figures in place, and InsightScreenView took no research cards.
describe('T-2507 L Options declutter', () => {
  const screen = (over = {}) => optionsScreen({ symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null, ui: UI,
    now: F.NOW, actions, renderers: FIXTURE_RENDERERS, data: SCREEN_DATA, staleAfter: 180, placed: true, ...over });
  const face = card => renderToStaticMarkup(<>{card.body}{card.footer || null}</>);

  it('Find a contract: three plain tools, the rest behind one More tools menu; no index switch (the page has one picker)', () => {
    const find = face(screen().cards.find(c => c.id === 'find'));
    const outside = find.replace(/<details[\s\S]*?<\/details>/, '');
    const shown = [...outside.matchAll(/data-drawer-launcher="(\w+)"/g)].map(m => m[1]);
    expect(shown).toEqual(['chain', 'oi', 'optionChart']);
    expect(text(outside)).toMatch(/Full option chain[\s\S]*Positions over time[\s\S]*Option chart/);
    expect(find).toMatch(/<details[^>]*data-tools-more=""[^>]*><summary>More tools<\/summary>/);
    expect(find).not.toMatch(/aria-label="Index pair"|aria-label="Context index"/);
    expect(Object.keys(DRAWERS)).not.toContain('oiTable');   // one strike table: the Positions by strike drawer
  });

  it('What this means: one sentence that does not repeat the KPI strikes; the figures and jargon are its drawer', () => {
    const means = screen().cards.find(c => c.id === 'means');
    expect(means.full).toBeUndefined();   // nothing opens in place on the face
    const body = text(face(means));
    expect(body).toMatch(/300 points apart/);
    expect(body).not.toMatch(/24,?900|25,?200/);   // the KPI tiles own the most put / call strikes
    const drawer = text(renderToStaticMarkup(<>{means.detail}</>));
    for (const part of ['Put OI max', 'PCR (OI) by window', 'ΔOI by strike']) expect(drawer).toContain(part);
  });

  it('Change in positions today: plain labels on the face, the one-strike ratio in the drawer', () => {
    const change = screen().cards.find(c => c.id === 'change');
    expect(change.title).toBe('Change in positions today');
    const t = text(face(change));
    expect(t).not.toMatch(/ATM strike PCR|\bATM\b|lakh units/);
    expect(t).toMatch(/Calls[\s\S]*Puts[\s\S]*Since/);
    expect(text(renderToStaticMarkup(<>{change.detail}</>))).toContain('ATM strike PCR');
  });

  it('the research cards join the options grid in the one urgency order (no second grid)', () => {
    const extra = [{ id: 'ideas', title: 'Past ideas on NIFTY 50', urgency: 'watch', body: <p>ideas</p> }, { id: 'ask', title: 'Ask about this', urgency: 'info', body: <p>ask</p> }];
    const page = renderToStaticMarkup(<InsightScreenView symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null} drawer={null}
      now={F.NOW} actions={actions} renderers={FIXTURE_RENDERERS} staleAfter={180} ui={UI} data={SCREEN_DATA} placed extraCards={extra} />);
    expect(page.match(/class="ui-page"/g)).toHaveLength(1);
    const order = gridCards(screen().cards, extra, 'session').map(c => c.id);
    expect(order).toContain('ideas');
    expect(order.indexOf('ideas')).toBeLessThan(order.indexOf('means'));   // a watch card reads before the info cards
    expect(order.at(-1)).toBe('ask');
    // while the options cards wait for their first read, the research cards wait too (nothing moves when they land)
    expect(gridCards([], extra, 'session')).toEqual([]);
  });

  // T-2621: the contract catalogue's 503 landing after the grid was drawn made Find a contract "act"; the re-sort moved
  // every card across the columns (CLS 0.189). The drawn order stays; only a different card set is ordered afresh.
  it('a card whose urgency rises after the grid is drawn keeps its place', () => {
    const extra = [{ id: 'ideas', title: 'Past ideas', urgency: 'info', body: null }, { id: 'ask', title: 'Ask', urgency: 'info', body: null }];
    const catalogue = read => ({ ...SCREEN_DATA, catalogue: read });
    const cardsWith = data => optionsScreen({ symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
      ui: UI, now: F.NOW, actions, renderers: FIXTURE_RENDERERS, staleAfter: 180, placed: true, data }).cards;
    const drawn = keepCardOrder(null, gridCards(cardsWith(catalogue({ data: null, error: '', loading: true })), extra, 'session'));
    const late = gridCards(cardsWith(catalogue({ data: null, error: 'Instrument catalogue HTTP 503', loading: false })), extra, 'session');
    expect(late.find(c => c.id === 'find').urgency).toBe('act');
    expect(late.map(c => c.id)).not.toEqual(drawn.ids);   // the urgency order alone would move Find a contract
    const kept = keepCardOrder(drawn.ids, late);
    expect(kept.ids).toEqual(drawn.ids);
    expect(kept.cards.find(c => c.id === 'find').urgency).toBe('act');   // the change shows on the card itself
    // a different card set is a new grid: the urgency order again
    const fewer = late.filter(c => c.id !== 'ask');
    expect(keepCardOrder(drawn.ids, fewer).ids).toEqual(fewer.map(c => c.id));
  });
});
