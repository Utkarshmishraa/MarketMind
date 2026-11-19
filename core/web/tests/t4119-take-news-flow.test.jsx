// T-4119 (owner 19 Nov 2026: use the news flow and the company facts to judge a technical idea): the Desk's "Take this?"
// summary says the stock's news flow and recent company facts exactly as the server worded them (row.news_sentiment), the
// against-the-flow line first, and says nothing when none was stored. SIMULATED row; the summary only picks the served lines.
// Failed on the old code: the summary had no news lines.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {TakeView} from '../components/desk/TakeThis';
import {newsFlowLines, takeStrings, takeSummary} from '../components/desk/take-summary';

const LINES = ['Against the news flow: 4 of 4 recent stories negative',
  'News on this name: 4 stories in 3 days: 4 negative, newest 2 h ago (against this side) · Negative labels so far: -0.50 % next session against the market (n 61, 25 sessions): measured edge',
  'Results out 13 Nov (Q2 FY27): Revenue up 20% YoY; PAT up 15% YoY.'];
const row = (news) => ({status: 'Ready', ...(news ? {news_sentiment: news} : {})});

describe('T-4119 the Take this summary carries the stock news flow', () => {
  it('picks the served lines in order, drops blanks and a bad shape, and caps them', () => {
    expect(newsFlowLines(row({lines: LINES, against: true}))).toEqual(LINES);
    expect(newsFlowLines(row({lines: ['', '  ', 'one', 7, null]}))).toEqual(['one']);
    expect(newsFlowLines(row({lines: 'not a list'}))).toEqual([]);
    expect(newsFlowLines(row(null))).toEqual([]);
    expect(newsFlowLines(row({lines: Array.from({length: 9}, (_, i) => `line ${i}`)}))).toHaveLength(6);
  });

  it('draws them under the record and counts them as screen words; a row without them draws none', () => {
    const summary = takeSummary({row: row({lines: LINES})});
    expect(summary.news).toEqual(LINES);
    expect(takeStrings(summary)).toEqual(expect.arrayContaining(LINES));
    const html = renderToStaticMarkup(<TakeView summary={summary} />);
    expect(html.match(/data-testid="take-news"/g)).toHaveLength(3);
    expect(html.indexOf('Against the news flow')).toBeLessThan(html.indexOf('Results out 13 Nov'));
    expect(renderToStaticMarkup(<TakeView summary={takeSummary({row: row(null)})} />)).not.toContain('take-news');
  });
});
