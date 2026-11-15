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
    {underlying: 'BANKNIFTY', delta_rupees_1pct: null, theta_session: null, vega: null},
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
    expect(words).toMatch(/BANKNIFTY 1 % move unknown a session unknown IV \+1 pt unknown/);
    expect(words).toMatch(/Margin now: unavailable \(Kite is not logged in\)/);
    expect(words).not.toMatch(/BANKNIFTY 1 % move ₹0/);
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
    expect(words).toMatch(/Index −2 % together −₹12,500/);
    expect(words).toMatch(/IV −5 pts unknown IV \+5 pts −₹9,000/);
    expect(words).toMatch(/Worst case comes from: NIFTY 24800 PE −₹9,000/);
    expect(words).not.toMatch(/25000 CE ₹2,000/);
    expect(words).toMatch(/After the worst move: unknown \(primary: Kite is not logged in\); the new margin itself: unknown/);
    const ok = text(render(<PortfolioRiskBody data={{...stress, margin_after: {now: 150000, funds_needed: 162500, after_reason: 'not modelled'}}} />));
    expect(ok).toMatch(/about ₹1,62,500(\.00)? needed \(margin now plus its loss\)/);
  });
  it('says plainly when the read failed or nothing is open', () => {
    expect(text(render(<PortfolioRiskBody error="HTTP 503" />))).toMatch(/Portfolio risk not read: HTTP 503/);
    expect(text(render(<PortfolioRiskBody data={{...READ, greeks: {by_underlying: []}}} />))).toMatch(/No open position/);
  });
});
