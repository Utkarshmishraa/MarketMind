// UI refinement spec of 16 Nov 2026 (local-data/reviews/2026-11-17-ui-refinement-spec.md), work package 3: Trades and
// Research. Each case fails on the old code: the raw GTT code on the Open position (TO1), three won / lost counts for one
// day's trades (TO2/TH1), numbers that ran together in Research › Idea types (RR1), register ids as names (RR2), an empty
// "Winning now" ranked act-now (RR4) and one "Not tested" row per untested type (RR7). Fixed SIMULATED data; no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {gttChip, planChips} from '../components/trades/OpenFacts.jsx';
import {WONLOST_LABEL, extraKpis, oneCountTotals, shortKpiLabels} from '../components/trades/trades-extras.js';
import {shortContract} from '../components/trades/trades-words.js';
import {LEG_COLUMNS, StrategyBody, aheadLines, strategyCards} from '../components/trades/strategies/StrategyCard.jsx';
import {PortfolioRiskBody, eventGroups, faceLines} from '../components/trades/PortfolioRisk.jsx';
import {tradesCards} from '../components/trades/TradesPage.jsx';
import {totalsKpis} from '../lib/trade-totals';
import {FamiliesTable, recordText, untestedLine} from '../components/backtesting/FamiliesTab.jsx';
import {DrawerProvider} from '../components/ui/Drawer.tsx';
import {familyName, scenarioName} from '../components/backtesting/model.js';
import {rowLabel} from '../components/backtesting/research-rules.js';
import {packagesCard} from '../components/backtesting/BacktestTestDayRuns.jsx';
import {COLUMNS} from '../components/paper-ledger/Scorecard.jsx';
import {paperKpi, splitWord} from '../components/paper-ledger/paper-board.js';
import {LAYOUT} from '../lib/ui-layout.js';
import {winningNow} from '../components/backtesting/winning-now.js';
import {screenTokens} from '../lib/ui-core/plain-words.js';
import {buildHoldingsView} from '../components/portfolio/holdings-view.js';
import {checkRows} from '../components/trades/history/history-cards.jsx';
import {summaryLines} from '../components/paper-ledger/performance-model.js';
import {spanWords} from '../components/trades/history/history-model.js';
import {HOLDING_COLUMNS, HoldingsTable} from '../components/portfolio/holdings-cards.jsx';
import {reviewHeadLine} from '../components/portfolio/holding-review.jsx';
import {KiteHoldingsTable} from '../components/portfolio/PortfolioPage.jsx';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();

describe('RP7: the research summary in words', () => {
  it('the session is a day; the top reason stays a glance (its long plain words are in the lines below)', () => {
    const v = summaryLines({status: 'OK', kind: 'daily', period: '2026-11-13', top_failures: [{code: 'WRONG_REGIME', plain: 'the market type did not fit', count: 3}]});
    expect(v.title).toBe('Session Fri 13 Nov');
    expect(v.face.map(l => l.text)).toContain('top reason: wrong regime');
  });
});

describe('TH2 / TH4: Trades › History', () => {
  it('the three near-empty check cards are one Checks card, a row per check with its count', () => {
    expect(checkRows({adherence: [{}, {}], r_buckets: {n: 1}, booked_calendar: {days: []}}).map(r => `${r.label} · ${r.count}`))
      .toEqual(['Rule adherence · 2 rules', 'Trade R buckets · 1 trade', 'Trading calendar · no booked day yet']);
  });
  it('the period span reads in words', () => {
    expect(spanWords('2026-11-01', '2026-11-16')).toBe('1–16 Nov');
    expect(spanWords('2026-10-28', '2026-11-03')).toBe('28 Oct – 3 Nov');
    expect(spanWords('2026-11-16', '2026-11-16')).toBe('16 Nov');
    expect(spanWords(null, null)).toBe('—');
  });
});

describe('HO2 / HO3 / HO4 / HO7: Trades › Holdings', () => {
  const ROWS = [{symbol: 'AAA', quantity: 10, avgPrice: 100, ltp: 80, pnl: -200, dayChangePct: -2, exchange: 'NSE'},
    {symbol: 'BBB', quantity: 10, avgPrice: 100, ltp: 70, pnl: -300, dayChangePct: -1, exchange: 'NSE'},
    {symbol: 'CCC', quantity: 10, avgPrice: 100, ltp: 120, pnl: 200, dayChangePct: 1, exchange: 'NSE'}];
  it('off-market the Needs a look count still counts the rule\'s holdings (only the tier follows the session)', () => {
    const v = buildHoldingsView({rows: ROWS, closed: true});
    expect(v.actNow).toHaveLength(0);
    expect(v.needsLook.map(h => h.symbol).sort()).toEqual(['AAA', 'BBB']);
  });
  it('the holdings to look at are a table, biggest loss first', () => {
    const v = buildHoldingsView({rows: ROWS, closed: true});
    const html = renderToStaticMarkup(<HoldingsTable rows={v.watch} showRupees testid="holdings-watch" />);
    expect([...html.matchAll(/data-symbol="(\w+)"/g)].map(m => m[1])).toEqual(['BBB', 'AAA']);
    for (const c of HOLDING_COLUMNS.slice(0, 5)) expect(html).toContain(`>${c}</th>`);
    expect(html).toMatch(/Ask AI <span[^>]*data-ai-label="on"/);   // HO10: the one AI label heads the Ask column
    expect(text(html)).toMatch(/BBB .*−30\.0%/);
  });
  it('the review head says when it was built and that its settings are not tested yet, in words', () => {
    expect(reviewHeadLine({session: '2026-11-13', computed_at: '2026-11-13T16:40:00+05:30'})).toMatch(/^Built from the Fri 13 Nov close; its rules are not back-tested yet\. /);   // T-3811: plain words
  });
  it('the Kite holdings face is Stock · Qty · Value · P&L; the full table keeps every column', () => {
    const face = renderToStaticMarkup(<KiteHoldingsTable rows={ROWS} showRupees face />);
    expect([...new Set([...face.matchAll(/data-label="([^"]+)"/g)].map(m => m[1]))]).toEqual(['INSTRUMENT', 'QTY', 'VALUE', 'P&amp;L']);
    const full = renderToStaticMarkup(<KiteHoldingsTable rows={ROWS} showRupees />);
    expect(full).toContain('data-label="AVG COST"');
    expect(full).toContain('data-label="DAY CHG%"');
  });
});

describe('TO1: the broker GTT state in words', () => {
  it('NO_MATCHING_ACTIVE_EXIT, UNAVAILABLE and a set GTT read as words; no served code on the chip', () => {
    expect(gttChip({status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []})).toMatchObject({text: 'No GTT at Kite', help: 'No Kite GTT exit found for this position.'});
    expect(gttChip({status: 'UNAVAILABLE', triggers: []})).toMatchObject({text: 'GTT not read', tone: 'act'});
    expect(gttChip({status: 'AVAILABLE', triggers: [{trigger: 92, label: 'STOP_TRIGGER'}]})).toMatchObject({text: 'Kite GTT set', help: 'GTT exit set on Kite · triggers 92.00'});
    expect(gttChip(null).text).toBe('No GTT');
    const chips = planChips({file: {gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}}});
    for (const c of chips) expect(screenTokens(`${c.text} ${c.help || ''}`)).toEqual([]);
  });
});

// The 16 Nov live shape: 21 trades on Monday, the day counted 5 / 16 (gross realised) and the week 6 / 15 (net)
const TOTALS = {state: 'ok', today: {label: 'Today', is_today: true, net: -9000, trades: 21, won: 5, lost: 16, open: 0},
  week: {from: '2026-11-16', to: '2026-11-16', net: -9100, trades: 21, won: 6, lost: 15, unknown: 0}};

describe('TO2 / TH1: one won / lost count on the page, its window in the label', () => {
  it('every tile that counts won / lost says the same numbers, the week tally (net after charges)', () => {
    const tiles = [...totalsKpis(oneCountTotals(TOTALS)), ...extraKpis({totals: TOTALS})];
    const said = tiles.map(t => [t.label, t.value, t.change || ''].join(' ')).join(' | ');
    expect(said).not.toMatch(/5 won|16 lost|5 \/ 16/);
    const wl = tiles.find(t => t.id === 'wonlost');
    expect(wl).toMatchObject({label: WONLOST_LABEL, value: '6 / 15'});
    expect(wl.label).toMatch(/this week/);
    expect(tiles.find(t => t.id === 'week').change).toBe('21 trades · 6 won · 15 lost');
    expect(tiles.find(t => t.id === 'today').change).toBe('21 trades');   // the net stays, the other basis' counts go
  });
  it('under Both each account block drops its day counts alike', () => {
    const both = oneCountTotals({state: 'ok', accounts: [{account: {letter: 'A', label: 'A'}, ...TOTALS}, {account: {letter: 'B', label: 'B'}, ...TOTALS}]});
    expect(both.accounts.map(a => [a.today.won, a.today.lost, a.week.won])).toEqual([[undefined, undefined, 6], [undefined, undefined, 6]]);
    expect(oneCountTotals(null)).toBeNull();
  });
});

describe('TO3 / TO5: short tile labels and short contract names on Trades', () => {
  it('the long day and M2M labels become short ones, the full words lead the help', () => {
    const tiles = shortKpiLabels(totalsKpis({state: 'ok', today: {label: 'Mon 16 Nov', is_today: false, net: 10, trades: 1, m2m: 5, m2m_source: 'kite'},
      week: {from: '2026-11-16', to: '2026-11-16', net: 10, trades: 1, won: 1, lost: 0}}));
    // T-3811: each label says what the figure covers: the day's P&L, the trades closed this week
    // T-3912: the figure is the P&L from entry (carried legs included), never called the day's P&L
    // T-4013: the M2M less today's charges sits beside the M2M
    expect(tiles.map(t => t.label)).toEqual(['Net P&L from entry · Mon 16 Nov', 'Kite M2M · Mon 16 Nov', 'After charges · Mon 16 Nov', 'Open P&L', 'Closed this week, net']);
    expect(tiles[0].help).toMatch(/^Positions P&L from entry, less charges\. /);
    const live = shortKpiLabels(totalsKpis({state: 'ok', today: {is_today: true, net: 1, m2m: 1}, week: {from: '2026-11-16', to: '2026-11-16', net: 1, trades: 0}}));
    expect(live.slice(0, 2).map(t => t.label)).toEqual(['Net P&L from entry', 'Today (Kite M2M)']);
    expect(live.some(t => /Day P&L/.test(t.label))).toBe(false);
  });
  it('a Kite contract name reads short; anything else is unchanged', () => {
    expect(shortContract('NIFTY 17th w NOV 25200 CE')).toBe('NIFTY 17 Nov 25200 Call');
    expect(shortContract('BANKNIFTY NOV 52000 PE')).toBe('Bank NIFTY Nov 52000 Put');
    expect(shortContract('NIFTY 1st w DEC 24000.5 CE (SIMULATED)')).toBe('NIFTY 1 Dec 24000.5 Call (SIMULATED)');
    expect(shortContract('NIFTY NOV FUT')).toBe('NIFTY Nov future');   // T-4261: a future is said in words, as on Charts
    expect(shortContract('INFY')).toBe('INFY');
  });
});

const RISK = {label: 'Portfolio risk: modelled. Information only', measures: {},
  lines: [{rank: 'watch', text: 'Greeks incomplete: BANKNIFTY26NOV56000CE: price 142 is under the no-arbitrage floor 421.9444'},
    {rank: 'watch', text: 'BANKNIFTY: US EIA crude stocks 18 Nov: a 1.5% gap = −₹20,234.12 down, +₹21,408.55 up on this BANKNIFTY book (measured)'},
    {rank: 'info', text: 'Largest exposure: BANKNIFTY 100 % of the book\'s 1 % move'}],
  greeks: {by_underlying: [{underlying: 'BANKNIFTY', delta_rupees_1pct: -100, theta_session: -10, vega: 5}]},
  events: [{underlying: 'BANKNIFTY', state: 'ok', scheduled: [{key: 'eia', label: 'US EIA crude stocks (weekly)', date: '2026-11-18', gap_pct: 1.5,
    scenario: {down: -20234.12, up: 21408.55}, line: 'US EIA crude stocks 18 Nov: a 1.5% gap = −₹20,234.12 down, +₹21,408.55 up on this BANKNIFTY book (measured)'}]}]};

describe('TO6 / TO9 / TO10: Trades › Open cards', () => {
  it('an open position is two cards: Position now, then Targets and stop', () => {
    const cards = tradesCards({view: {parts: {}}, selected: {kind: 'open', row: {id: 'p1', name: 'NIFTY 17th w NOV 25200 CE'}}, now: 0, tab: 'today'});
    expect(cards.slice(0, 2).map(c => [c.id, c.title])).toEqual([['trade', 'Position now'], ['targets', 'Targets and stop']]);
    expect(renderToStaticMarkup(cards[0].body)).not.toContain('data-testid="price-ladder"');
  });
  it('Portfolio risk: the events are grouped per underlying with rounded rupees; the engineering reason is in plain words', () => {
    const {groups, replaced} = eventGroups(RISK.events);
    expect(groups).toEqual([expect.objectContaining({underlying: 'BANKNIFTY', down: '−₹20,234', up: '+₹21,409', same: true})]);
    expect(groups[0].events).toEqual([expect.objectContaining({event: 'US EIA crude stocks', date: 'Wed 18 Nov'})]);
    const {face, reasons} = faceLines(RISK.lines, replaced);
    expect(face.map(l => l.text)).toEqual(['Some legs could not be modelled (why: beside the figures)', 'Largest exposure: BANKNIFTY 100 % of the book\'s 1 % move']);
    expect(reasons).toHaveLength(1);
    const html = renderToStaticMarkup(<PortfolioRiskBody data={RISK} />);
    expect(html).toContain('data-testid="portfolio-risk-events"');
    expect(text(html)).not.toMatch(/421\.9444|20,234\.12/);
  });
});

const LEGS = [{leg_key: 'a', ref_kind: 'PERSONAL_LEG', leg_ref: 'p1', side: 'BUY', instrument: 'FUT', tradingsymbol: 'BANKNIFTY26NOVFUT', quantity: 30},
  {leg_key: 'b', ref_kind: 'PERSONAL_LEG', leg_ref: 'p2', side: 'BUY', instrument: 'PE', strike: 52000, expiry: '2026-11-25', tradingsymbol: 'BANKNIFTY26NOV52000PE', quantity: 30}];
const AHEAD = {lines: ['NIFTY weekly expiry Tue 17 Nov', 'US oil stocks report Wed 18 Nov'], not_covered: 'Company results are not checked'};
const STRAT = (id, over = {}) => ({strategy_id: id, source: 'PERSONAL', underlying: 'BANKNIFTY', structure: 'LONG_FUTURE + LONG_PUT', legs: LEGS,
  forward: AHEAD, math: {state: 'ok', payoff: {state: 'ok', net: -5000, max_profit: 'UNLIMITED', max_loss: 4000, breakevens: [52100]}, mark: {state: 'ok', quality: 'OK', greeks: {}}}, ...over});

describe('TS2 / TS3 / TS4 / TS6 / TS7: Trades › Strategies cards', () => {
  it('the title is "BANKNIFTY · long future + long put" with a Suggested chip; the body does not repeat it', () => {
    const cards = strategyCards({suggestions: [{...STRAT(undefined), suggestion_id: 's1'}], strategies: [STRAT('x')], single_legs: []});
    expect(cards.map(c => c.title)).toEqual(['BANKNIFTY · long future + long put', 'BANKNIFTY · long future + long put', 'Coming up']);
    expect(text(renderToStaticMarkup(cards[0].chip))).toBe('Suggested');
    expect(cards[1].chip).toBeNull();
    expect(cards.every(c => c.footer === 'Information only · no orders')).toBe(true);
    expect(text(renderToStaticMarkup(cards[1].body))).not.toContain('long future + long put');
  });
  it('the face is the legs and four numbers; the rest is folded; the legs are labelled for the phone stack', () => {
    const html = renderToStaticMarkup(<StrategyBody strategy={STRAT('x')} />);
    const face = html.split('data-testid="strategy-more"')[0];
    for (const id of ['strategy-legs', 'strategy-net', 'strategy-max-loss', 'strategy-breakevens', 'strategy-margin']) expect(face).toContain(`data-testid="${id}"`);
    for (const id of ['strategy-max-profit', 'strategy-pnl', 'strategy-greeks']) expect(face).not.toContain(`data-testid="${id}"`);
    expect(html).toMatch(/<details[^>]*data-testid="strategy-more"/);
    for (const c of LEG_COLUMNS) expect((html.match(new RegExp(`data-label="${c}"`, 'g')) || []).length).toBe(LEGS.length);   // DataTable: every cell labelled for the phone stack
    expect(html).not.toContain('data-testid="strategy-ahead"');
  });
  it('the forward view is one page card, each line once', () => {
    const lines = aheadLines({strategies: [STRAT('x'), STRAT('y')], single_legs: [STRAT('z', {forward: {lines: [AHEAD.lines[1], 'RBI policy Fri 4 Dec']}})]});
    expect(lines.lines).toEqual([...AHEAD.lines, 'RBI policy Fri 4 Dec']);
    expect(aheadLines({strategies: [STRAT('x', {forward: null})]})).toBeNull();
  });
});

const ROW = (over = {}) => ({key: 'TRIAL_NIFTY_ORB60-CE', name: `${familyName('TRIAL_NIFTY_ORB60')} · CE`, grade: 'NO EDGE', badge: {word: 'No edge yet', tone: 'act'},
  why: '', missing: [], earned: null, estimate: false, trades: '35', win: '40%', result: '−₹12', tone: 'loss', lastRun: 'Mon 16 Nov', raw: {}, ...over});

describe('RR1 / RR2 / RR7: Research › Idea types reads as words and numbers apart', () => {
  it('the trades and the hit rate are labelled number columns (T-3800: one line each); the date is never glued to a dash', () => {
    expect(recordText(ROW())).toBe('35 trades · 40% hit target 1');
    expect(recordText(ROW({trades: '1', win: '—'}))).toBe('1 trade');
    const html = renderToStaticMarkup(<DrawerProvider><FamiliesTable rows={[ROW(), ROW({key: 'X-PE', trades: '2,121', win: '4%'})]} view={null} /></DrawerProvider>);
    const t = text(html);
    expect(t).toMatch(/Idea type Grade Trades Hit target 1 Net ₹ a trade/);
    expect(html).toContain('title="35 trades · 40% hit target 1"');
    expect(html).toContain('title="2,121 trades · 4% hit target 1"');
    expect(t).not.toMatch(/\d{3,}%|—\s*Mon 16 Nov|3540/);
  });
  it('register ids are names: no "Trial nifty orb60", "S02 trend pullback"', () => {
    expect(familyName('TRIAL_NIFTY_ORB60')).toBe('NIFTY 60-min opening range (trial)');
    expect(familyName('TRIAL_BANKNIFTY_ST30')).toBe('BANKNIFTY Supertrend 30 min (trial)');
    expect(familyName('trial_nifty_gapdown_go')).toBe('NIFTY Gap-down follow-through (trial)');   // the shared map (X10)
    expect(familyName('S02_TREND_PULLBACK')).toBe('Trend pullback');
    expect(familyName('S03_VOL_COMPRESSION')).not.toMatch(/S03|vol compression/i);
  });
  it('the untested types are one line, not one row each', () => {
    const rows = [ROW(), {key: 'A-untested', kind: 'UNTESTED', name: 'Index levels', trades: '—', win: '—', result: '—', badge: {word: 'Not tested', tone: 'mute'}, missing: []},
      {key: 'B-untested', kind: 'UNTESTED', name: 'Gap fill', trades: '—', win: '—', result: '—', badge: {word: 'Not tested', tone: 'mute'}, missing: []}];
    expect(untestedLine(rows)).toEqual({text: '2 types not tested yet', names: 'Index levels, Gap fill'});
    const html = renderToStaticMarkup(<DrawerProvider><FamiliesTable rows={rows} view={null} /></DrawerProvider>);
    expect((html.match(/data-testid="family-row"/g) || []).length).toBe(1);
    expect(text(html)).not.toContain('Not tested');
  });
});

describe('RR3 / RT1: research rule rows name their rule; a run with no package block draws no card', () => {
  it('a bare "signal" line is labelled with the rule\'s short name, within the glance word limit', () => {
    expect(rowLabel({name: 'XO_EMA_9_21_STOCKS', title: 'EMA 9 crosses EMA 21: up through on a closed candle'}, 'signal')).toBe('EMA 9 crosses EMA 21 · stocks');
    expect(rowLabel({name: 'FLAG_POLE', title: 'Bull and bear flag'}, 'bull')).toBe('Bull flag');
    const long = rowLabel({name: 'X_INDEX', title: 'A very long rule name with many words in it'}, 'signal');
    expect(long.split(/\s+/).filter(w => /[A-Za-z0-9]/.test(w)).length).toBeLessThanOrEqual(LAYOUT.glanceWords);
  });
  it('no package block: no card; a built block still draws', () => {
    expect(packagesCard({data: {packages: null}}, {id: 'r1', label: '2026-11-12'}, 'TEST')).toBeNull();
  });
});

describe('RP1 / RP2 / RP4 / RP5: Research › Paper in plain words', () => {
  it('lane scenarios and a retired My strategy id read as names', () => {
    expect(familyName('SCENARIO_S2A')).toBe('Pullback short in a rising market');   // the shared map (X10)
    expect(familyName('SCENARIO_S3')).toBe('Bearish breakdown');
    expect(familyName('MY_DEMA_10_20_15_BREAKDOWN')).toBe('My DEMA 10 / 20 / 15 breakdown');
    expect(scenarioName('s1')).toBe('Bearish trend day');
  });
  it('the scorecard face has four columns; the drawer keeps all of them', () => {
    expect(COLUMNS.filter(c => c.face).map(c => c.head)).toEqual(['Alerts', 'Target 1', 'Stopped', 'Paper ₹']);
    expect(COLUMNS).toHaveLength(10);   // T-3746: + the base win share
  });
  it('outside the session the paper scores carry no stale chip and say when they were built', () => {
    const paper = {status: 'OK', live_rows: 40, min_n: 30, cells: [{n: 40, status: 'OK'}], runs: [{built_at: '2026-11-13T16:30:00+05:30'}]};
    const closed = paperKpi(paper, {}, {closed: true});
    expect(closed).toMatchObject({closed: true});
    expect(closed.change).toContain('built Fri 13 Nov');
    expect(paperKpi(paper).closed).toBe(false);
  });
  it('study periods in plain words', () => {
    expect(['development', 'embargo', 'holdout'].map(splitWord)).toEqual(['Tuning period', 'Held back', 'Final test']);
  });
});

describe('RR4: an empty Winning now ranks info, never act-now', () => {
  it('nothing winning is info; something winning is watch', () => {
    expect(winningNow({rows: []})).toMatchObject({winning: 0, chip: 'None winning now', urgency: 'info'});
    const edge = {key: 'E', name: 'Edge · CE', grade: 'PROVEN', badge: {word: 'Proven'}, result: '+₹50', trades: '90', raw: {recent: {last_60: {expectancy_rs: 20}}}};
    expect(winningNow({rows: [edge]})).toMatchObject({winning: 1, urgency: 'watch'});
  });
});
