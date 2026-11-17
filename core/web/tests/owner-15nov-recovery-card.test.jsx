// Owner 15 Nov 2026: the "Chance to recover by expiry" card. Fixed SIMULATED answers shaped like math.recovery of
// GET /api/trades/personal/strategy-workbench, static render, no pixels. Fails on the old code: there was no recovery
// card, no market-implied odds wording and no position finder on Trades > Open.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const {RecoveryBody, recoveryOf} = await import('../components/trades/strategies/RecoveryCard.jsx');
const {recoveryWords} = await import('../components/trades/strategies/recovery-words.js');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();

const LIVE = {state: 'ok', information_only: true, quality: 'LIVE', market_open: true, at: '2026-11-16T11:00:00+05:30',
  odds_label: 'market-implied odds, not a forecast',
  touch_label: 'barrier approximation (reflection principle, no drift): market-implied odds of touching the breakeven before expiry, not a forecast',
  underlying: {price: 24900, at: '2026-11-16T10:59:55+05:30'},
  expiry: {date: '2026-11-17', at: '2026-11-17T15:30:00+05:30', session_hours_left: 10.75, sessions_after_today: 1},
  breakeven: {price: 25150, points: 250, pct: 1.0, direction: 'UP', past_now: false, all: [25150]},
  finish_odds: {value: 0.1834, state: 'MODELLED', reason: null},
  touch_odds: {value: 0.3612, state: 'APPROXIMATE', reason: null},
  decay: {value: -412.5, state: 'MODELLED', change: -1856.25, hours: 4.5, until: '2026-11-16T15:30:00+05:30', label: 'MODELLED'},
  lines: [{key: 'stay', spot: 24900, move_points: 0, pnl: -11250},
    {key: 'your_way', spot: 25150, move_points: 250, pnl: 0, basis: 'average high - low of the last 14 completed sessions'},
    {key: 'against', spot: 24650, move_points: -250, pnl: -11250, basis: 'average high - low of the last 14 completed sessions'}],
  pnl_now: -6750};

describe('chance to recover by expiry', () => {
  it('words every server figure in plain lines, with the odds labelled market-implied', () => {
    const html = text(renderToStaticMarkup(<RecoveryBody recovery={LIVE} name="NIFTY" />));
    expect(html).toContain('Breakeven and odds by expiry');   // T-3811: a neutral title
    expect(html).toContain('Live · 11:00 IST');
    expect(html).toContain('Breakeven at expiry 25,150: 250 points (1%) above NIFTY now (24,900)');
    expect(html).toContain('Odds NIFTY finishes past breakeven at expiry: 18% · market-implied odds, not a forecast');
    expect(html).toContain('Odds NIFTY touches breakeven before expiry: 36% · ');
    expect(html).not.toContain('barrier approximation');   // T-3811: the model's name stays out of the card
    expect(html).toContain('Time decay: about ₹412.50 lost per session hour if NIFTY stays here, at today\'s IV (4.5 session hours to 15:30)');
    expect(html).toContain('If NIFTY stays here (24,900): −₹11,250.00 from your entry at expiry, against −₹6,750.00 now');   // T-3811
    expect(html).toContain('If it moves 1 average day\'s range your way (+250 points to 25,150): ₹0.00 from your entry at expiry');
    expect(html).toContain('If it moves 1 average day\'s range against you (−250 points to 24,650): −₹11,250.00 from your entry at expiry');
    expect(html).toContain('not advice. Nothing here places an order');
    expect(html).not.toMatch(/\b(buy|sell|exit now|hold on|you should)\b/i);
  });

  it('a missing IV shows unknown with the reason, never 0', () => {
    const why = 'no implied volatility for the 25000 CE (no quote and no IV for this leg)';
    const rec = {...LIVE, finish_odds: {value: null, state: 'UNKNOWN', reason: why}, touch_odds: {value: null, state: 'UNKNOWN', reason: why},
      decay: {value: null, state: 'UNKNOWN', reason: 'no implied volatility for the 25000 CE'}};
    const html = text(renderToStaticMarkup(<RecoveryBody recovery={rec} name="NIFTY" />));
    expect(html).toContain(`finishes past breakeven at expiry: unknown (${why})`);
    expect(html).toContain(`touches breakeven before expiry: unknown (${why})`);
    expect(html).toContain('Time decay: unknown (no implied volatility for the 25000 CE)');
    expect(html).not.toContain('0%');
  });

  it('off-market it shows the last good values with their time', () => {
    const rec = {...LIVE, quality: 'OFF_MARKET', market_open: false, underlying: {price: 24900, at: '2026-11-13T15:29:00+05:30'}};
    const words = recoveryWords(rec, 'NIFTY');
    expect(words.status).toBe('Market closed: last good values from 13 Nov, 15:29');
    expect(renderToStaticMarkup(<RecoveryBody recovery={rec} name="NIFTY" />)).toContain('data-market="closed"');
  });

  it('an unavailable read says why; the Open tab finds the position in its single leg or its strategy', () => {
    expect(text(renderToStaticMarkup(<RecoveryBody recovery={{state: 'unavailable', reason: 'no option leg: there is no expiry to recover by'}} />)))
      .toContain('Not known: no option leg: there is no expiry to recover by');
    // UI spec TO9: off-market the one line says the market is closed; inside a card of its own the title is not repeated
    const closed = {state: 'unavailable', market_open: false, reason: 'no underlying price'};
    expect(text(renderToStaticMarkup(<RecoveryBody recovery={closed} name="NIFTY" head={false} />)))
      .toBe('Market closed: not known until the underlying has a price (no underlying price) Information only: what the option prices imply, not advice. Nothing here places an order.');
    const leg = id => ({ref_kind: 'PERSONAL_LEG', leg_ref: id});
    const bench = {single_legs: [{underlying: 'NIFTY', legs: [leg('7')], math: {recovery: LIVE}}],
      strategies: [{underlying: 'BANKNIFTY', legs: [leg('8'), leg('9')], math: {recovery: {...LIVE, pnl_now: 1}}}]};
    expect(recoveryOf(bench, 7)).toEqual({recovery: LIVE, underlying: 'NIFTY', grouped: false});
    expect(recoveryOf(bench, '9').grouped).toBe(true);
    expect(recoveryOf(bench, '10')).toBeNull();
  });
});
