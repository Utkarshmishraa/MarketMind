// T-3769: the "Your day" card on Trades > Today says the trades service's read (core/trades/day_score.py) in plain words:
// the midday check-in lines, the post-market review with each trade against its plan, alerts shown and sounded, the net
// after charges, a day that is not a session said so, and no internal code or advice on screen. Old behaviour: no such card
// on Today. Fixed answers, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {YourDayBody} from '../components/trades/YourDay';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|at_target|past_stop|instrument=/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const ACCOUNT = {id: 'primary', letter: 'a', label: 'Account A', role: 'book'};
const POST = {kind: 'POST', trades: [
  {id: 'a', name: 'NIFTY 25000 CE', left: 'at_target', words: 'left at or beyond its first target', r_multiple: 1, net: 6000, alerts_shown: 5, alerts_sounded: 2},
  {id: 'b', name: 'NIFTY 24800 PE', left: 'past_stop', words: 'left past the stop of its plan', r_multiple: -1.22, net: -2000, alerts_shown: null, alerts_sounded: null}],
  lines: [{rank: 'watch', text: '1 of 2 trades with a plan stayed inside its stop: 1 reached a first target, 0 left before its stop or first target, 1 left past its stop.'},
    {rank: 'info', text: 'Net after charges +₹4,000.'}],
  unavailable: [{part: 'alerts_taken_vs_skipped', reason: 'kept in the Ideas day review table; not joined here yet'}]};
const MIDDAY = {kind: 'MIDDAY', lines: [{rank: 'info', text: '2 open legs, +₹900 open; 1 trade closed, +₹500 booked after charges.'}],
  unavailable: [{part: 'room_today', reason: 'kept by the Ideas service; Home shows it'}]};

describe('Trades > Today: Your day', () => {
  it('after the close: each trade against its plan, alerts shown and sounded, the net, and what is not joined yet', () => {
    const words = text(render(<YourDayBody data={{state: 'POST', label: 'Your day, scored: facts', accounts: [{account: ACCOUNT, post_market: POST}]}} />));
    expect(words).toMatch(/After the close/);
    expect(words).toMatch(/NIFTY 25000 CE/);
    expect(words).toMatch(/left at or beyond its first target/);
    expect(words).toMatch(/left past the stop of its plan/);
    expect(words).toMatch(/5 shown, 2 sounded/);
    expect(words).toMatch(/Net after charges \+₹4,000/);
    expect(words).toMatch(/not joined here yet/);
    expect(words).not.toMatch(CODE);
    expect(words).not.toMatch(/you should|…/i);   // facts, never advice or a cut-off text
  });
  it('a trade with no recorded alerts shows a dash, never zero shown', () => {
    const html = render(<YourDayBody data={{state: 'POST', label: 'x', accounts: [{account: ACCOUNT, post_market: POST}]}} />);
    expect(text(html)).not.toMatch(/0 shown/);
    expect(html).toContain('data-testid="day-post"');
  });
  it('midday: the open book line and what is kept elsewhere', () => {
    const words = text(render(<YourDayBody data={{state: 'MIDDAY', label: 'x', accounts: [{account: ACCOUNT, midday: MIDDAY}]}} />));
    expect(words).toMatch(/Midday check-in/);
    expect(words).toMatch(/2 open legs, \+₹900 open; 1 trade closed/);
    expect(words).toMatch(/Home shows it/);
  });
  it('two accounts are named and never mixed; a non-session and an early morning say why', () => {
    const two = text(render(<YourDayBody data={{state: 'POST', label: 'x', accounts: [{account: ACCOUNT, post_market: POST}, {account: {id: 'second', letter: 'b', label: 'Account B'}, post_market: {...POST, trades: []}}]}} />));
    expect(two).toMatch(/Account A/);
    expect(two).toMatch(/Account B/);
    expect(text(render(<YourDayBody data={{state: 'NOT_A_SESSION', state_reason: 'not a verified trading day', accounts: []}} />))).toMatch(/Not a trading session: not a verified trading day/);
    expect(text(render(<YourDayBody data={{state: 'BEFORE_MIDDAY', state_reason: 'the check-in comes at 12:30', accounts: []}} />))).toMatch(/comes at 12:30/);
    expect(text(render(<YourDayBody data={null} error="no answer" />))).toMatch(/Your day could not be read: no answer/);
  });
});
