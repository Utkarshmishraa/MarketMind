import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { losingTypeLines } from '../lib/keep-gains.js';
import LosingTypes from '../components/personal/LosingTypes.jsx';
import IdeaTypeResults from '../components/personal/IdeaTypeResults.jsx';
import Performance from '../components/personal/Performance.jsx';
import { ideaTypeRows } from '../components/personal/idea-types.js';

// T-993 parts 3 and 5 (owner 17 Oct 2026; finding T-981): Trades › History › Performance shows the trade types that lost
// you money (thin contracts, own calls; analytics `losing_types`) as one checklist card next to "Results by idea type",
// and that card opens with the ideas vs own calls scoreboard (`by_idea_type.scoreboard`). Mocked analytics bodies
// (SIMULATED), no clock needed (the server sends the lookback). Before this round neither the card, losingTypeLines nor
// the scoreboard rows existed. Facts about his own trades: no buy or sell words, nothing blocked (D-006).
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const ADVICE = /\b(buy|sell|should|don['’]t|avoid|stop trading)\b/i;
const LOSING = {state: 'OK', lookback_days: 60, from: '2026-08-31', trades: 140, band_unknown: 3, not_checked: 0,
  not_told: [{type: 'BEFORE_TRIGGER', reason: 'cannot be told'}],
  rows: [{type: 'OWN_CALL', trades: 123, priced: 123, wins: 45, losses: 78, net_pnl: -4580, n_unpriced: 0},
    {type: 'THIN', trades: 9, priced: 8, wins: 2, losses: 6, net_pnl: -1210, n_unpriced: 1}]};
const BY_TYPE = {trades: 6, not_checked: 0,
  rows: [{kind: 'IDEA', idea_type: 'VWAP_RECLAIM', trades: 3, wins: 2, losses: 1, net_pnl: 1400, n_unpriced: 0},
    {kind: 'OWN_CALL', idea_type: null, trades: 3, wins: 1, losses: 1, net_pnl: -800, n_unpriced: 1}],
  scoreboard: [{kind: 'IDEA', trades: 3, priced: 3, wins: 2, losses: 1, net_pnl: 1400, n_unpriced: 0, win_rate_pct: 66.7, avg_net: 466.67},
    {kind: 'OWN_CALL', trades: 3, priced: 2, wins: 1, losses: 1, net_pnl: -800, n_unpriced: 1, win_rate_pct: 50, avg_net: -400}]};

describe('Trade types that lost you money (T-993 part 3)', () => {
  it('words each losing type with your own record over the lookback', () => {
    const v = losingTypeLines(LOSING);
    expect(v.lines.map(l => l.text)).toEqual([
      'Own calls: 45 of 123 won, net −₹4,580 (60 days)',
      'Thin contracts: 2 of 9 won, net −₹1,210 (60 days)']);
    expect(v.lines[1].unpriced).toBe('1 trade without a known result left out of the net');
    expect(v.notes).toContain('3 trades have no recorded contract volume, so they are not counted as thin.');
    expect(v.notes.some(n => /before they triggered/.test(n))).toBe(true);
  });

  it('has an honest empty state and says when the record was not sent', () => {
    expect(text(renderToStaticMarkup(<LosingTypes losingTypes={{...LOSING, rows: [], band_unknown: 0}} />)))
      .toContain('No losing trade type in the last 60 days.');
    expect(text(renderToStaticMarkup(<LosingTypes losingTypes={undefined} />)))
      .toContain('Not available: the trades service did not send the trade-type record.');
    expect(losingTypeLines({state: 'UNAVAILABLE', reason: 'the lookback is not readable'}).unavailable)
      .toBe('Not available: the lookback is not readable.');
  });

  it('is one checklist card of History › Performance, plain words, no advice and no codes', () => {
    const data = {overview: {}, equity: [], calendar: [], coverage: {}, period: {from: '2026-10-01', to: '2026-10-31'},
      by_idea_type: BY_TYPE, losing_types: LOSING};
    const html = renderToStaticMarkup(<Performance data={data} period="month" trades={[]} initialCharts={{equity: false}} noCharts />);
    expect(html).toContain('data-testid="losing-types"');
    const card = text(renderToStaticMarkup(<LosingTypes losingTypes={LOSING} />));
    expect(card).toContain('Trade types that lost you money');
    expect(card).toContain('Own calls: 45 of 123 won, net −₹4,580 (60 days)');
    expect(card).not.toMatch(/OWN_CALL|THIN\b|BEFORE_TRIGGER|band/);
    expect(card).not.toMatch(ADVICE);
  });
});

describe('Ideas vs your own calls (T-993 part 5)', () => {
  it('formats the served scoreboard pair: trades, win rate, net and per trade', () => {
    expect(ideaTypeRows(BY_TYPE).scoreboard).toEqual([
      {key: 'score-ideas', name: 'From MarketMind ideas', own: false, trades: 3, winRate: '67%', net: '+₹1,400', perTrade: '+₹467', tone: 'up'},
      {key: 'score-own', name: 'Your own calls', own: true, trades: 3, winRate: '50%', net: '−₹800', perTrade: '−₹400', tone: 'down'}]);
    const none = ideaTypeRows({...BY_TYPE, scoreboard: [{kind: 'OWN_CALL', trades: 0, net_pnl: null, win_rate_pct: null, avg_net: null}]});
    expect(none.scoreboard[0]).toMatchObject({winRate: '—', net: 'unknown', perTrade: 'unknown'});
  });

  it('heads the Results by idea type card (one home), not a second card', () => {
    const t = text(renderToStaticMarkup(<IdeaTypeResults byIdeaType={BY_TYPE} />));
    expect(t).toContain('Ideas vs your own calls');
    expect(t).toContain('From MarketMind ideas 3 67% +₹1,400 +₹467');
    expect(t).toContain('Your own calls 3 50% −₹800 −₹400');
    expect(t).not.toMatch(ADVICE);
  });
});
