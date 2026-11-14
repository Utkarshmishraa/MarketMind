// T-3590: the Desk's "Take this?" shows your own record on the idea's type, joined on the row's served family to the
// trades service's results by idea type. Proof: the figures equal the Trades page's results row for the same family.
// Old behaviour: the summary had no record line. Fixed SIMULATED data, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {TakeView} from '../components/desk/TakeThis';
import {NO_RECORD, recordLines, takeStrings, takeSummary} from '../components/desk/take-summary';
import Results from '../components/trades/Results';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const FAMILY = 'INTRADAY_44EMA_PULLBACK';
const ROW = {key: 'idea:O1', kind: 'idea', label: 'Buy NIFTY NOV 25300 CE (SIMULATED)', status: 'Ready', family: FAMILY, numbers: []};
const PART = {state: 'ok', row: {from: '2026-10-15', to: '2026-11-14', trades: 15}, help: 'Your closed trades.',
  by_type: [{kind: 'IDEA', family: FAMILY, trades: 12, won: 7, lost: 5, net: 8400},
    {kind: 'IDEA', family: 'OPENING_RANGE_RETEST', trades: 2, won: 0, lost: 2, net: -900},
    {kind: 'OWN_CALL', family: null, trades: 1, won: 1, lost: 0, net: 50}], losing: []};

describe("Take this? · your record on this idea type", () => {
  it('says the trades, won and net of the same family as the Trades results row, in plain words', () => {
    const [line] = takeSummary({row: ROW, results: PART}).record;
    expect(line).toMatch(/^Your record on 44 EMA pullback/);
    expect(line).toMatch(/: 12 trades, 7 won, net \+₹8,400(\.00)? \(last 30 days\)$/);
    expect(line.length).toBeLessThan(100);
    // the Trades page's own row of the same family says the same figures
    const trades = text(render(<Results part={PART} />));
    const net = line.match(/net (\S+)/)[1];
    expect(trades).toContain('12 trades · 7 won · 5 lost');
    expect(trades).toContain(`Net ${net}`);
    const s = takeSummary({row: ROW, results: PART});
    expect(text(render(<TakeView summary={s} />))).toContain(line);
    expect(takeStrings(s).join(' ')).not.toMatch(CODE);
  });

  it('an unknown family or no trades of yours on it says so; an unread or refused read says nothing', () => {
    expect(recordLines(null, PART)).toEqual([NO_RECORD]);
    expect(recordLines('MY_NEW_SETUP', PART)).toEqual([NO_RECORD]);
    expect(recordLines(FAMILY, {state: 'ok', by_type: []})).toEqual([NO_RECORD]);
    expect(recordLines(FAMILY, null)).toEqual([]);
    expect(recordLines(FAMILY, {state: 'unreadable', word: 'Your results', reason: 'x'})).toEqual([]);
  });

  it('both accounts: one named line each, never one mixed figure', () => {
    const both = {state: 'ok', accounts: [{...PART, account: {label: 'Account A'}},
      {state: 'ok', row: PART.row, by_type: [], account: {label: 'Account B'}}]};
    expect(recordLines(FAMILY, both)).toEqual([expect.stringMatching(/^Account A: Your record on 44 EMA pullback \(intraday\): 12 trades/),
      `Account B: ${NO_RECORD}`]);
  });
});
