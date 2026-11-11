// Owner 11 Nov 2026 ("get a new list by 3:15, so he can buy a few in the market's end hours"): the Dashboard's "Ideas on
// the Desk" card shows the PROVISIONAL next-session list built in session (about 15:10), each setup with CE / PE and its
// level, the grade, the day's move and the owner's hold rule, the overnight gap note once, and beside waiting ideas too;
// after the close the final list says what changed. Every word is the ideas service's. Fixed SIMULATED body; no pixels.
// Old code: nextSetups had no grade / day move / hold / overnight / changes, and the card hid the list while ideas waited.
import {describe, expect, it} from 'vitest';
import {nextSetups, watchlistView} from '../lib/tomorrow-watchlist.js';

const PROVISIONAL = {desk_visible: true, state: 'UPCOMING', provisional: true, label: 'RESEARCH',
  title: 'Provisional · for tomorrow · built 15:10', heading: 'Provisional · for tomorrow · built 15:10: 2 picks',
  overnight: 'Overnight hold: bought before the close, held into the next open. The open can gap either way, for you or against you.',
  changes: null,
  picks: [
    {symbol: 'MOVER', plain: {direction: 'CE, bullish', day_move: 'Up 4.0 % today so far', hold: 'Your hold rule: monthly option 2-3 days.'},
      live: {grade: 'On paper', triggers: [{level: 104, side: 'CE'}]}},
    {symbol: 'NIFTY', plain: {direction: 'PE, bearish', day_move: 'Down 0.8 % today so far',
      hold: 'Your hold rule: NIFTY weekly at most 2 days, monthly option 2-3 days.'},
      live: {grade: 'Not tested', triggers: [{level: 23950, side: 'PE'}]}}]};

describe('the provisional next-session list on the Dashboard', () => {
  it('each setup: CE or PE and the level, the grade, the day\'s move and the hold rule; the overnight note once', () => {
    const next = nextSetups(PROVISIONAL);
    expect(next.heading).toBe('Provisional · for tomorrow · built 15:10: 2 picks');
    expect(next.provisional).toBe(true);
    expect(next.first.map(p => [p.symbol, p.levels, p.extra])).toEqual([
      ['MOVER', 'CE above 104.00', 'On paper · Up 4.0 % today so far · Your hold rule: monthly option 2-3 days.'],
      ['NIFTY', 'PE below 23,950.00', 'Not tested · Down 0.8 % today so far · Your hold rule: NIFTY weekly at most 2 days, monthly option 2-3 days.']]);
    expect(next.overnight).toMatch(/gap either way/);
  });

  it('after the close the final list says what changed against the 15:10 list', () => {
    const final = {...PROVISIONAL, provisional: false, overnight: '', heading: "For Fri 13 Nov, from Thu 12 Nov's close: 2 picks",
      changes: {added: ['NEW'], dropped: ['MOVER'], text: 'Since the 15:10 list: added NEW. dropped MOVER.'}};
    const next = nextSetups(final);
    expect(next.provisional).toBe(false);
    expect(next.changes).toBe('Since the 15:10 list: added NEW. dropped MOVER.');
    expect([next.first[0].levels, next.first[0].extra]).toEqual(['CE above 104.00', '']);   // the extra words belong to the in-session list
    const view = watchlistView(final);
    expect(view.changes).toBe('Since the 15:10 list: added NEW. dropped MOVER.');
  });

  it('the watchlist card carries the day\'s move and the hold rule per pick and the overnight note', () => {
    const view = watchlistView(PROVISIONAL);
    expect(view.provisional).toBe(true);
    expect(view.overnight).toMatch(/^Overnight hold/);
    expect(view.items[0].dayMove).toBe('Up 4.0 % today so far');
    expect(view.items[1].hold).toMatch(/NIFTY weekly at most 2 days/);
  });
});
