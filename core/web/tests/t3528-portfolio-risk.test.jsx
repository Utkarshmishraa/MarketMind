// T-3528 (owner 14 Nov 2026, multi-leg strategies Phase 3): the "Portfolio risk" card on Trades > Today shows the trades
// service's read (core/trades/portfolio_risk.py) in plain words: act now, watch, info in that order; unknown said as
// unknown, never 0; margin unavailable said so; no order control. Old behaviour: no such card. Fixed SIMULATED
// answer, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {PortfolioRiskBody} from '../components/trades/PortfolioRisk';
import {tradesCards} from '../components/trades/TradesPage';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

const READ = {
  information_only: true, label: 'Portfolio risk: MODELLED from your open legs. Information only: it never blocks an alert or a trade; no orders placed',
  measures: {stress: 'MODELLED: the change of the open legs\' Black-Scholes value from now in each scenario'},
  lines: [
    {rank: 'info', text: 'Largest exposure: NIFTY 61 % of the book\'s 1 % move'},
    {rank: 'act', text: 'Protection on NIFTY does not lower the worst modelled loss (−₹4,000.00 with it)'},
    {rank: 'watch', text: 'Greeks incomplete: BANKNIFTY56000CE: no quote and no IV for this leg'},
  ],
  greeks: {by_underlying: [
    {underlying: 'NIFTY', delta_rupees_1pct: -8508.62, theta_session: -1200.5, vega: 310.2},
    {underlying: 'BANKNIFTY', delta_rupees_1pct: null, theta_session: null, vega: null,
      incomplete: ['BANKNIFTY 25th w NOV 56000 CE: no price of the underlying is held']},
  ]},
  margin: {primary: {state: 'not_read', word: 'not read', reason: 'Kite is not logged in'}},
};

describe('Trades > Today: Portfolio risk', () => {
  it('ranks act now, then watch, then info, as the service ranked them', () => {
    const html = render(<PortfolioRiskBody data={{...READ, lines: [READ.lines[1], READ.lines[2], READ.lines[0]]}} />);
    const ranks = [...html.matchAll(/data-rank="(\w+)"/g)].map(m => m[1]);
    expect(ranks).toEqual(['act', 'watch', 'info']);
    expect(text(html)).toMatch(/Act now Protection on NIFTY does not lower/);
  });
  it('says unknown for a figure the service could not compute, never 0, and margin unavailable with its reason', () => {
    const words = text(render(<PortfolioRiskBody data={READ} />));
    // T-3800: one sensitivity table (underlying x 1 % move / one session / IV +1 pt); the reason named once beside it
    expect(words).toMatch(/Underlying 1 % move One session of time IV \+1 pt/);
    // T-3811: an underlying with no figure is one line with its reason, never a row of three 'unknown' cells
    expect(words).not.toMatch(/BANKNIFTY unknown unknown unknown/);
    expect(words).toMatch(/NIFTY −₹8,509 −₹1,20\d \+₹310/);
    expect(words).toMatch(/BANKNIFTY not modelled: BANKNIFTY 25 Nov 56000 Call: no price of the underlying is held .*Kite logged in/);
    expect(words).toMatch(/Margin now unknown/);
    expect(words).toMatch(/Margin now unknown: Kite is not logged in/);
    expect(words).not.toMatch(/BANKNIFTY ₹0/);
    expect(words).toMatch(/Information only/);
  });
  it('has no order control and no internal code on screen', () => {
    const html = render(<PortfolioRiskBody data={READ} />);
    expect(html).not.toMatch(/<button|<form|<input/);
    expect(text(html)).not.toMatch(CODE);
  });
  it('is one of Today\'s cards, under the alerts', () => {
    const ids = tradesCards({view: {parts: {}}, selected: null, now: 0, tab: 'today'}).map(c => c.id);
    expect(ids.slice(-2)).toEqual(['alerts', 'portfolio-risk']);
  });
  it('T-3517: shows the book on each index move with IV shifts, the legs behind the worst case and the funds after it; unknown stays unknown', () => {
    const stress = {...READ,
      moves: [{move_pct: -2, basis: 'the others by their beta', change: -12500, iv: [{iv_shift_points: -5, change: null}, {iv_shift_points: 5, change: -9000}]}],
      drivers: [{name: 'NIFTY 24800 PE', change: -9000}, {name: 'NIFTY 25000 CE', change: 2000}],
      margin_after: {now: null, funds_needed: null, now_reason: 'primary: Kite is not logged in', after_reason: 'not modelled'}};
    const words = text(render(<PortfolioRiskBody data={stress} />));
    // T-3800: one scenario matrix (index move x IV shift, unchanged in the middle)
    expect(words).toMatch(/Index move IV −5 pts IV unchanged IV \+5 pts/);
    expect(words).toMatch(/Index −2 % unknown −₹12,500 −₹9,000/);
    expect(words).toMatch(/Worst case comes from: NIFTY 24800 PE −₹9,000/);
    expect(words).not.toMatch(/25000 CE ₹2,000/);
    expect(words).toMatch(/Funds needed after the worst move unknown/);
    expect(words).toMatch(/Funds needed after the worst move unknown: primary: Kite is not logged in/);
    expect(words).toMatch(/The new margin after the move: unknown \(not modelled\)/);
    const ok = text(render(<PortfolioRiskBody data={{...stress, margin_after: {now: 150000, funds_needed: 162500, after_reason: 'not modelled'}}} />));
    expect(ok).toMatch(/Funds needed after the worst move about ₹1,62,500(\.00)?/);
  });
  it('T-3800: events grouped per underlying, the modelled gap stated once, next event first and the rest folded', async () => {
    const {eventGroups} = await import('../components/trades/PortfolioRisk');
    const ev = (d, name) => ({line: `${name} ${d}: a 1.5% gap = −₹20,131 down, +₹21,311 up on this BANKNIFTY book (house size)`, label: name, date: d,
      gap_pct: 1.5, gap_basis: 'house size', scenario: {down: -20131.27, up: 21311.46}});
    const events = [{underlying: 'BANKNIFTY', expiry: '2027-01-25', state: 'ok', scheduled: [ev('2026-11-25', 'US GDP estimate'), ev('2026-11-18', 'US EIA report'),
      ev('2026-12-04', 'RBI policy')]},
      {underlying: 'PAGEIND', expiry: '2026-11-23', state: 'ok', scheduled: [{line: 'US EIA report 18 Nov: scenario not modelled (no underlying price)',
        label: 'US EIA report', date: '2026-11-18', gap_pct: 1.5, scenario: {unavailable: 'no underlying price'}}]}];
    const {groups, replaced} = eventGroups(events);
    expect(groups.map(g => [g.underlying, g.events.length, g.same])).toEqual([['BANKNIFTY', 3, true], ['PAGEIND', 1, true]]);
    expect(groups[0].events[0].date).toBe('Wed 18 Nov');
    expect(replaced.size).toBe(4);
    const html = render(<PortfolioRiskBody data={{...READ, events, lines: [...READ.lines, {rank: 'watch', text: `BANKNIFTY: ${events[0].scheduled[0].line}`}]}} />);
    const words = text(html);
    expect((words.match(/−₹20,131/g) || []).length).toBe(1);   // the same figure once, never on every event row
    expect(words).toMatch(/BANKNIFTY · 3 events before the Mon 25 Jan expiry A 1.5 % gap \(house size\) on this book: −₹20,131 if down, \+₹21,311 if up/);
    expect(words).toMatch(/Next: Wed 18 Nov · US EIA report 2 more events/);
    expect(words).toMatch(/PAGEIND · 1 event .* Not modelled: no price of the underlying is held/);
    expect(html).toContain('data-testid="portfolio-risk-event-more"');
  });
  it('T-3800: the reasons name the missing input in plain words', async () => {
    const {plainWhy} = await import('../components/trades/PortfolioRisk');
    expect(plainWhy('NIFTY 17th w NOV 25200 CE: price 122.45 is under the no-arbitrage floor 405.6797'))
      .toMatch(/^NIFTY 17 Nov 25200 Call: its last price 122.45 is below what it is worth exercised now \(405.68\), so the price is out of date/);
    expect(plainWhy('no implied volatility for NIFTY 17th w NOV 25200 CE')).toMatch(/NIFTY 17 Nov 25200 Call: its option price is out of date or missing/);
    expect(plainWhy("primary: a tracked account's pair: Kite's margin is read for your own account only")).toBe('primary: a tracked account: Kite gives the margin of your own account only');
    expect(plainWhy('something else')).toBe('something else');
  });
  it('says plainly when the read failed or nothing is open', () => {
    expect(text(render(<PortfolioRiskBody error="HTTP 503" />))).toMatch(/Portfolio risk not read: HTTP 503/);
    expect(text(render(<PortfolioRiskBody data={{...READ, greeks: {by_underlying: []}}} />))).toMatch(/No open position/);
  });
});
