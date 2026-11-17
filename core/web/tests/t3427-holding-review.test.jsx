// T-3427 (owner 13 Nov 2026): Holdings › the holding review cards draw the ideas service's review as served: one card
// per holding (action chip, stop, target, horizon, odds, a chart link with the levels), the riskiest first, accounts
// apart, the "After you exit" card, and the research label. Fails on the old code (no review cards existed).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {afterExitCard, holdingReviewCards, reviewCard, reviewChartHref, REVIEW_LABEL} from '../components/portfolio/holding-review.jsx';
import {DrawerProvider} from '../components/ui/Drawer.tsx';

const holding = (symbol, action, word) => ({symbol, state: 'OK', action, action_text: word, avg_price: 1538.94, sector: 'Capital Goods',
  stop: {price: 1066.76, basis: 'under the support zone', status: 'UNCALIBRATED'},
  targets: [{price: 1538.94, kind: 'BREAK_EVEN'}, {price: 1656.7, kind: 'RESISTANCE'}],
  short: {stop: '1,066.76 (10.8% under)', target: '1,538.94 (break-even, +28.7%)', more_targets: '1,656.70',
    horizon: 'median 162 sessions, 75% within 298', odds: '69% within 252 sessions (321 of 466 past starts)'},
  reasons: ['a', 'b', 'c'], horizon: {text: 'past rises', basis: 'starts overlap'}, fundamentals: {text: 'Fundamentals not available'},
  history: {sessions: 2291, from: '2017-08-11', to: '2026-11-12', source: 'backtest day store'}});

const REVIEW = {state: 'OK', session: '2026-11-12', computed_at: '2026-11-12T16:40:00+05:30', label: REVIEW_LABEL,
  accounts: [
    {account: 'primary', label: 'Account A', role: 'tracked', state: 'NOT_READ', reason: 'holdings not read (HTTP 503)', holdings: []},
    {account: 'second', label: 'Account B (main)', role: 'book', state: 'OK', holdings: [
      holding('COCHINSHIP', 'HOLD', 'Hold to target'), holding('SHIPWAVES', 'EXIT', 'Exit below stop'),
      {symbol: 'NEWCO', state: 'NO_HISTORY', action: null, reasons: ['no day bars stored for NEWCO']}]}],
  after_exit: {ideas: [{symbol: 'TCS', setup: 'stock buy (trend breakout) above 3,100', entry_low: 3100, entry_high: 3125,
    stop: 3010, target: 3180, horizon_text: 'up to 10 sessions', grade: 'SMALL EDGE', record: ['Backtest: 400 modelled trades']}]}};

const html = (card) => renderToStaticMarkup(<DrawerProvider><div>{card.chip}{card.body}</div></DrawerProvider>);

describe('T-3427 holding review cards', () => {
  // UI spec HO1 (16 Nov): one table card, a row per holding (exit first); each holding's card opens in the drawer
  it('draws one table card, a row per holding, exit first, with the served words and the research label', () => {
    const cards = holdingReviewCards(REVIEW);
    expect(cards.map(c => c.id)).toEqual(['review-head', 'after-exit']);
    const head = html(cards[0]);
    expect(head).toContain(REVIEW_LABEL);
    expect(head).toContain('Account A: holdings not read (HTTP 503)');
    expect([...head.matchAll(/data-testid="review-row" data-symbol="(\w+)"/g)].map(m => m[1])).toEqual(['SHIPWAVES', 'COCHINSHIP', 'NEWCO']);
    expect(head).toContain('no day bars stored for NEWCO');
    expect(head).not.toContain('UNCALIBRATED');
    const coch = html(reviewCard(holding('COCHINSHIP', 'HOLD', 'Hold to target'), {account: 'second', at: REVIEW.computed_at}));
    // T-3811: the served figures in plain words (what the odds are odds of, what the target level is)
    for (const text of ['Hold to target', '1,066.76 (10.8% below the price)', '1,538.94, +28.7% (your buy price)', '1,656.70',
      'median 162 sessions, 75% within 298', 'reached it within a year in 321 of 466 past cases (69%)', 'Capital Goods', 'RESEARCH']) {
      expect(coch).toContain(text);
    }
    expect(head).toMatch(/data-symbol="SHIPWAVES" data-action="EXIT">.*?data-tone="act"/);
  });

  it('links the chart on day bars with the average cost, stop and first two targets drawn', () => {
    const href = reviewChartHref(holding('COCHINSHIP', 'HOLD', 'Hold to target'), REVIEW.computed_at);
    const q = new URLSearchParams(href.split('?')[1]);
    expect(href.startsWith('/charts?')).toBe(true);
    expect(Object.fromEntries(['symbol', 'tf', 'entry', 'stop', 't1', 't2'].map(k => [k, q.get(k)]))).toEqual(
      {symbol: 'COCHINSHIP', tf: 'day', entry: '1538.94', stop: '1066.76', t1: '1538.94', t2: '1656.7'});
  });

  it('After you exit lists the edge-graded ideas with their record, or says why there are none', () => {
    const with_ = html(afterExitCard(REVIEW.after_exit));
    for (const text of ['TCS', 'entry 3100–3125', 'stop 3010', 'target 3180', 'up to 10 sessions', 'SMALL EDGE', 'Backtest: 400 modelled trades']) {
      expect(with_).toContain(text);
    }
    expect(html(afterExitCard({ideas: [], reason: 'the researched ideas could not be read (OSError)'})))
      .toContain('the researched ideas could not be read (OSError)');
  });

  it('a review not computed yet is one waiting card; no read is no card', () => {
    expect(holdingReviewCards({state: 'WAITING', reason: 'none is stored yet'})).toEqual(
      [{id: 'review-waiting', title: 'Holding review', state: 'na', reason: 'none is stored yet'}]);
    expect(holdingReviewCards(null)).toEqual([]);
  });
});
