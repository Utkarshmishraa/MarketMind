// T-3216 (owner 7 Nov 2026): an idea on a name of its session's evening list says "On tonight's list" on the Desk, from the
// fact the ideas service stamped when it saw the idea; and how the ideas on the lists' names did against every other idea
// is one line of the watchlist's results. Every word comes from the service. SIMULATED answers.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {WatchlistResults} from '../components/dashboard/TomorrowWatchlist';
import {onListLine, resultsView} from '../lib/tomorrow-watchlist.js';

const FACT = {label: "On tonight's list (#3 of 12)", words: "On tonight's list", rank: 3, count: 12, session: '2026-11-06'};
const GROUPS = "Ideas on the list's names: 7, 2 made money, 5 lost, together +₹7,970 per lot (+₹1,139 an idea). "
  + 'Every other idea: 40, 15 made money, 20 lost, together −₹3,100 per lot (−₹78 an idea). Paper results after costs, not a tested edge.';

describe("On tonight's list", () => {
  it('reads the mark from the idea row, else from the alert, and says nothing for any other idea', () => {
    expect(onListLine({on_list: FACT})).toBe("On tonight's list (#3 of 12)");
    expect(onListLine(null, {payload: {detail: {on_tonights_list: FACT}}})).toBe("On tonight's list (#3 of 12)");
    expect(onListLine({on_list: null}, {payload: {detail: {}}})).toBe('');
    expect(onListLine(undefined)).toBe('');
  });
  it('shows the listed names against every other idea in the results block', () => {
    const results = {state: 'READY', title: "How Fri 6 Nov's list did", summary: {text: 'Fri 6 Nov list: 3 of 7 worked.'},
      over_time: {text: 'Last 1 list: 3 of 7 worked.', rows: [], groups_text: GROUPS}, picks: []};
    const view = resultsView(results);
    expect(view.groups).toBe(GROUPS);
    expect(render(<WatchlistResults results={view} />)).toContain('Every other idea: 40');
    expect(resultsView({...results, over_time: {text: 'x', rows: []}}).groups).toBe('');
  });
});
