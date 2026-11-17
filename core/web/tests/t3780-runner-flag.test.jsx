// T-3780 (owner 7 Nov 2026: "never filter a strong runner off the watchlist: flag it"): a strong runner kept on
// Tomorrow's watchlist shows its flag in the service's words (ideas/tomorrow_watchlist_read.plain_runner). Old behaviour:
// no such line. Mocked pick bodies; behaviour, not pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {WatchlistItems} from '../components/dashboard/TomorrowWatchlist';
import {pickView} from '../lib/tomorrow-watchlist.js';

const FLAG = 'Strong runner: down 8.0% today, top 5% of the day\'s moves; kept although outside the top 12';
const pick = runner => ({symbol: 'RUNNER', plain: {direction: 'Down', runner, why: 'Opened lower.', also: []}});

describe('the strong runner flag', () => {
  it('a runner kept on the list carries its flag line; any other pick none', () => {
    const items = [pickView(pick(FLAG)), pickView(pick(''))];
    expect(items.map(i => i.runner)).toEqual([FLAG, '']);
    const html = render(<WatchlistItems items={items} />);
    expect(html.match(/data-testid="watchlist-runner"/g)).toHaveLength(1);
    expect(html.replace(/&#x27;/g, "'")).toContain(FLAG);
  });
});
