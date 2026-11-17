// T-3811 (owner live pass 17 Nov 2026: "verify content on ui ... weird wording and data seems incorrect"): Trades > Open
// says what each figure covers and whose legs it reads. Fails on the old code: Portfolio risk read every account's legs
// whatever the selector said and printed rows and grids of 'unknown'; the price said the time it was READ ("last close
// 08:03"); the keep-gains line named a second, gross figure beside the net one; the plan exit was "in 417 min"; Open
// listed the 30 days of closed trades that History lists too, each marked REVIEW READY; a closed trade with no net said
// only "not known"; Given back said "Not available" before the open while the strip showed the last session; the P&L at
// expiry did not say from what. Fixed SIMULATED data, a fixed clock, no network, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {PortfolioRiskBody, faceLines, protectionWords, scopeWords} = await import('../components/trades/PortfolioRisk.jsx');
const {keepText, nowWords} = await import('../components/trades/trades-words.js');
const {planChips} = await import('../components/trades/OpenFacts.jsx');
const {extraKpis, riskLine} = await import('../components/trades/trades-extras.js');
const {default: TradesList} = await import('../components/trades/TradesList.jsx');
const {moveLines, oddsLines} = await import('../components/trades/strategies/recovery-words.js');

const NOW = Date.parse('2026-11-17T08:25:00+05:30');   // Tue 17 Nov 2026, before the open
// the shell's session answer before the open (core/orchestrator/session_mode.py shape), as in tests/t1098-empty-state
const PRE_OPEN = {mode: 'PRE_OPEN', trading_day: true, as_of: '2026-11-17T09:05:00+05:30', opens_in_seconds: 600,
  schedule: {segments: {CM_CAS: {continuous: ['09:15', '15:30']}, FO: {continuous: ['09:15', '15:40']}}}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();

const NOT_KNOWN = {delta_rupees_1pct: null, theta_session: null, vega: null};
const RISK = {label: 'Portfolio risk: MODELLED (SIMULATED)', measures: {},
  accounts: [{id: 'second', letter: 'b', label: 'Account B (main)'}],
  lines: [
    {rank: 'watch', text: 'Stress unknown: NIFTY: no implied volatility for NIFTY 17th w NOV 25200 CE; PAGEIND: no price of the underlying is held'},
    {rank: 'watch', text: 'Greeks incomplete: NIFTY 17th w NOV 25200 CE: price 122.45 is under the no-arbitrage floor 405.6823'},
    {rank: 'info', text: 'Protection on NIFTY saves +₹40,648.68 in the worst scenario; cost ₹31,434.00'}],
  greeks: {by_underlying: [
    {underlying: 'NIFTY', legs: ['NIFTY 17th w NOV 25200 CE'], ...NOT_KNOWN, incomplete: ['NIFTY 17th w NOV 25200 CE: price 122.45 is under the no-arbitrage floor 405.6823']},
    {underlying: 'PAGEIND', legs: ['PAGEIND NOV 32000 CE'], ...NOT_KNOWN, incomplete: ['PAGEIND NOV 32000 CE: no price of the underlying is held']}]},
  moves: [-3, -1, 1, 3].map(m => ({move_pct: m, change: null, iv: [{iv_shift_points: -5, change: null}, {iv_shift_points: 5, change: null}]})),
  stress: {reason: 'not every underlying could be stressed, so no combined figure', per_underlying: []},
  hedges: [{underlying: 'NIFTY', what: 'long NIFTY JAN FUT protected by NIFTY JAN 25000 PE', premium_paid: 31434, protection_now: 22792.25,
    worst_without: -83218.52, worst_with: -42569.84, saves: 40648.68}],
  margin: {second: {state: 'ok', margin: 53702.25, account: {label: 'Account B (main)'}},
    primary: {state: 'not_read', reason: 'Kite is not logged in', account: {label: 'Account A'}}}};

describe('Portfolio risk: the selected account, each unknown said once', () => {
  it('names whose open legs it covers', () => {
    expect(scopeWords(RISK.accounts, RISK.greeks.by_underlying)).toBe('Account B (main) · 2 open legs');
    expect(scopeWords(undefined, RISK.greeks.by_underlying)).toBe('Every Kite account · 2 open legs');
    expect(text(render(<PortfolioRiskBody data={RISK} />))).toMatch(/^Account B \(main\) · 2 open legs/);
  });
  it('an underlying with no figure is one line, an all-unknown scenario grid is one line, never a cell of unknown', () => {
    const words = text(render(<PortfolioRiskBody data={RISK} />));
    expect(words).not.toMatch(/\bunknown unknown\b/);
    expect((words.match(/\bunknown\b/g) || []).length).toBeLessThanOrEqual(2);   // was 36 cells and lines on 17 Nov
    expect(words).toMatch(/NIFTY not modelled: NIFTY 17 Nov 25200 Call: its last price 122.45 is below/);
    expect(words).toMatch(/PAGEIND not modelled: PAGEIND Nov 32000 Call: no price of the underlying is held/);
    expect(words).toMatch(/Together: not modelled: not every underlying could be stressed/);
    expect(render(<PortfolioRiskBody data={RISK} />)).not.toContain('<table');
  });
  it('a known figure stays on the face; a row with no figure folds into one line', () => {
    const half = {...RISK, greeks: {by_underlying: [{underlying: 'BANKNIFTY', legs: ['a', 'b'], delta_rupees_1pct: 13353.71, theta_session: -415.17, vega: 2730.92},
      RISK.greeks.by_underlying[1]]}, moves: [{move_pct: -3, change: -50748.6, iv: []}, {move_pct: 3, change: null, iv: []}]};
    const words = text(render(<PortfolioRiskBody data={half} />));
    expect(words).toMatch(/BANKNIFTY \+₹13,354 −₹415 \+₹2,731/);
    expect(words).toMatch(/Index −3 % −₹50,749/);
    expect(words).toMatch(/Index \+3 %: not modelled/);
    expect(words).not.toMatch(/₹0\b/);
  });
  it('the two lines about legs that could not be modelled are one; the protection says which leg protects which', () => {
    const {face} = faceLines(RISK.lines, new Set(), RISK.hedges);
    expect(face.map(l => l.text)).toEqual(['Some legs could not be modelled (why: beside the figures)',
      'Your NIFTY Jan 25000 Put protects your NIFTY Jan future: in the worst modelled move the pair loses ₹42,570 instead of ₹83,219 (₹40,649 less). It cost ₹31,434 and is worth ₹22,792 now.']);
    expect(protectionWords({saves: 100})).toBe('Your protection protects your position: it lowers the worst modelled loss by ₹100.');
  });
  it('the margin rows carry the account names, never primary / second', () => {
    const words = text(render(<PortfolioRiskBody data={RISK} />));
    expect(words).toMatch(/Margin now · Account B \(main\) ₹53,702\.25/);
    expect(words).toMatch(/Margin now · Account A unknown: Kite is not logged in/);
    expect(words).not.toMatch(/\((primary|second)\)/);
  });
});

describe('the open position says what each figure is', () => {
  it('off-market the price names the session it closed, never the time it was read', () => {
    const n = {price: 122.45, at: '2026-11-17T02:33:13Z', word: 'last close', help: 'Last traded price · Mon 16 Nov close · read Tue 08:03'};
    expect(nowWords(n, NOW)).toBe('Mon 16 Nov close');
    expect(nowWords({...n, help: 'no day here'}, NOW)).toBe('last close 08:03');
    expect(nowWords({word: 'live', at: '2026-11-17T09:20:00+05:30'}, NOW)).toBe('live 09:20');
  });
  it('one figure at the stop, after charges; the keep-gains line names no second figure', () => {
    expect(keepText({word: 'locked', stop: 125.25, locks: 7943})).toBe('stop 125.25 keeps a gain');
    expect(keepText({word: 'trail', stop: 105, locks: 750})).toBe('trail stop to 105.00 (locks +₹750.00 before charges)');
    expect(riskLine({risk: {state: 'keeps', value: -7677.59, text: 'Stop keeps ₹7,678'}}).text).toBe('Stop keeps ₹7,678 after charges');
    expect(riskLine({risk: {state: 'no_stop', value: null, text: 'No stop'}}).text).toBe('No stop');
  });
  it('the plan exit says its clock time and the wait in hours', () => {
    const chip = planChips({file: {time: {minutes_to_plan_exit: 417, plan_exit_at: '2026-11-17T15:15+05:30', plan_exit_applies: true}}})
      .find(c => c.key === 'plan-exit');
    expect(chip.text).toBe('Plan exit 15:15 (in 6 h 57 min)');
    expect(planChips({file: {time: {minutes_to_plan_exit: 42}}}).find(c => c.key === 'plan-exit').text).toBe('Plan exit in 42 min');
  });
  it('the P&L at expiry says it is from your entry, against the P&L now', () => {
    const rec = {pnl_now: 7033, touch_label: 'barrier approximation (reflection principle, no drift): market-implied odds of touching the breakeven before expiry, not a forecast',
      touch_odds: {value: 0.95}, finish_odds: {value: 0.48},
      lines: [{key: 'stay', spot: 25291.1, pnl: -3155.75}, {key: 'your_way', spot: 25567.59, move_points: 276.49, pnl: 86703.5}]};
    expect(moveLines(rec, 'NIFTY')[0].text).toBe('If NIFTY stays here (25,291.1): −₹3,155.75 from your entry at expiry, against +₹7,033.00 now');
    expect(oddsLines(rec, 'NIFTY')[1].label).toBe('market-implied odds of touching the breakeven before expiry, not a forecast');
  });
});

describe('the KPI strip and the closed list on Open', () => {
  it('Given back says the shown session\'s value, not the before-the-open words, when the strip shows an earlier session', () => {
    const totals = {today: {is_today: false, label: 'Mon 16 Nov'}, week: {to: '2026-11-16', won: 6, lost: 15}};
    const given = extraKpis({totals, notes: {state: 'ok', given_back: null, best: null}, sessionMode: PRE_OPEN}).find(k => k.id === 'givenback');
    expect(given.value).toBe('₹0');
    expect(given.reason).toBeUndefined();
  });
  const row = (id, day, extra = {}) => ({id, name: `NIFTY 17th w NOV 25${id}00 CE`, net: -100, pct: -1, entry: 100, exit: 99, qty: 65, day,
    exit_at: `${day}T10:00:00+05:30`, word: 'lost', ...extra});
  const VIEW = {parts: {open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: [row('1', '2026-11-16'), row('2', '2026-11-16'),
    row('3', '2026-11-13', {net: null, word: 'not known', help: 'no fills-based P&L for this leg (entry, exit or quantity unknown)'})]},
    totals: {state: 'ok', today: {label: 'Mon 16 Nov', is_today: false}, week: {to: '2026-11-16'}}}};
  const list = tab => text(renderWithQuery(<TradesList view={VIEW} now={NOW} selectedId={null} onSelect={() => {}} onSync={() => {}}
    syncing={false} syncMsg="" tab={tab} seen={new Set(['1'])} />));
  it('Open lists the closes of the shown session only, says once how many are not opened yet; History keeps the 30 days', () => {
    const open = list('today');
    expect(open).toMatch(/Closed · Mon 16 Nov 2/);
    expect(open).toMatch(/1 not opened yet: open one for its review/);
    expect(open).not.toMatch(/Review ready/);
    expect(open).not.toMatch(/25300/);   // the 13 Nov trade is History's
    const history = list('history');
    expect(history).toMatch(/Closed · last 30 days 3/);
  });
  it('a closed trade with no net says why', () => {
    expect(list('history')).toMatch(/Net not known: no fills-based P&L for this leg/);
  });
});

const {coverageLine} = await import('../components/trades/history/history-model.js');
const {strategyCards, maxLossNote} = await import('../components/trades/strategies/StrategyCard.jsx');
const {strategyKpis} = await import('../components/trades/strategies/StrategiesView.jsx');
const {oddsWords, levelWords, stopWords, reviewHeadLine, reviewRows} = await import('../components/portfolio/holding-review.jsx');
const {holdingsKpis} = await import('../components/portfolio/holdings-template.jsx');
const {KiteHoldingsTable} = await import('../components/portfolio/PortfolioPage.jsx');

describe('History, Strategies and Holdings in plain words', () => {
  it('History says what the trade count covers and what each gap means', () => {
    expect(coverageLine({coverage: {trades: 25, sessions: 2, pnl_unknown: 1, r_unknown: 1}, period: {from: '2026-11-01', to: '2026-11-17'}}))
      .toBe('25 trades closed on 2 trading days, 1–17 Nov · 1 has no net (fills not read), left out of the rupee figures · 1 had no stop, so its result in R is not known');
  });
  const leg = k => ({leg_key: k, ref_kind: 'PERSONAL_LEG', leg_ref: k});
  const WB = {suggestions: [{suggestion_id: 's1', underlying: 'NIFTY', structure: 'LONG_FUTURE + LONG_PUT', legs: [leg('f'), leg('p')]}],
    strategies: [], single_legs: [{strategy_id: 'one:f', underlying: 'NIFTY', structure: 'LONG_FUTURE', legs: [leg('f')]},
      {strategy_id: 'one:p', underlying: 'NIFTY', structure: 'LONG_PUT', legs: [leg('p')]},
      {strategy_id: 'one:c', underlying: 'NIFTY', structure: 'LONG_CALL', legs: [leg('c')]}]};
  it('Strategies draws a leg once: a leg on a suggested grouping is not repeated as its own card', () => {
    expect(strategyCards(WB).map(c => c.id)).toEqual(['s1', 'one:c']);
  });
  it('a long future\'s max loss says it is the price going to zero', () => {
    expect(maxLossNote({structure: 'LONG_FUTURE'}, {max_loss: 1646060}, true, {})).toBe('only if the price fell to zero; see the stress for real moves');
    expect(maxLossNote({structure: 'LONG_FUTURE + LONG_PUT'}, {max_loss: 4000}, true, {})).toBe('at expiry');
  });
  it('the Strategies strip names the underlyings the book total could not include', () => {
    const risk = {greeks: {by_underlying: [{underlying: 'NIFTY', delta_rupees_1pct: null}, {underlying: 'BANKNIFTY', delta_rupees_1pct: 13353}], total: {delta_rupees_1pct: null}},
      stress: {}, margin: {second: {state: 'ok', margin: 53702.25, account: {label: 'Account B (main)'}}, primary: {state: 'ok', margin: 1, account: {label: 'Account A'}}}};
    const kpis = strategyKpis(WB, risk);
    expect(kpis.find(k => k.id === 'delta').reason).toBe('Not modelled for NIFTY (no usable price), so no total');
    expect(kpis.find(k => k.id === 'margin').label).toBe('Margin now · Account B (main)');
  });
  it('the holding review says what the odds, the target and the stop are', () => {
    expect(oddsWords('99% within 252 sessions (896 of 905 past starts)')).toBe('reached it within a year in 896 of 905 past cases (99%)');
    expect(levelWords('1,108.00 (resistance, +1.7%)')).toBe('1,108.00, +1.7% (the next resistance level)');
    expect(levelWords('929.64 (break-even, +25.8%)')).toBe('929.64, +25.8% (your buy price)');
    expect(stopWords('1,048.58 (3.8% under)')).toBe('1,048.58 (3.8% below the price)');
    expect(reviewHeadLine({computed_at: '2026-11-16T19:51:27+05:30'})).toMatch(/^Built from the Mon 16 Nov close; its rules are not back-tested yet\./);
    expect(reviewRows([{symbol: 'SHIPWAVES', state: 'NO_HISTORY', reasons: ['no day bars stored for SHIPWAVES']}])[0].verdict)
      .toBe('Not reviewed: no day bars stored for SHIPWAVES');
  });
  it('before the open the holdings tiles and the day column say so, never "Not available" or a 0 move', () => {
    const kite = {valued: [{}], allocation: [{}], total: 100, pnl: 5, pnlPct: 5, dayPct: 0, dayRs: 0, excluded: 0};
    const tiles = holdingsKpis({kite, kiteAt: null, kiteReason: null, broker: null, needsLook: 0, showRupees: true, closed: true, session: PRE_OPEN});
    const today = tiles.find(t => t.id === 'today'), needs = tiles.find(t => t.id === 'needs');
    expect([today.value, needs.value]).toEqual(['Not open', 'Not open']);
    expect(today.change).toBeTruthy();
    const rows = [{symbol: 'SBIN', quantity: 56, avgPrice: 938.88, ltp: 1090.5, pnl: 8490.55, dayChangePct: 0}];
    const html = renderWithQuery(<KiteHoldingsTable rows={rows} showRupees closed preOpen="Market opens at 09:15" />);
    expect(html).toContain('data-testid="day-before-open"');
    expect(text(html)).not.toMatch(/\+0\.00/);
  });
});
