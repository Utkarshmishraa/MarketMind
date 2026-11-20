// T-4307 items 1 and 5 (live review 20 Nov 2026, market closed): the Home index tile read '25,514.3 now' under a closed
// session and its range bar had no label. A last-session tile says 'close'; the bar says what it spans; an open session
// still says 'now'.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {IndexToday} from '../components/dashboard/parts';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const closedRow = {symbol: 'NIFTY', last: 25514.3, previous_close: 25227.95, move_label: 'Thu 19 Nov', last_session: {high: 25514.3, low: 25104.8}};
const liveRow = {symbol: 'NIFTY', last: 25400, low: 25300, high: 25450, open: 25320, previous_close: 25227.95};

describe('Home index range bar key', () => {
  it('says close and names the range when the session is over', () => {
    const key = /index-range-key[^>]*>(.*?)<\/small>/.exec(render(<IndexToday row={closedRow} prev={null} />))?.[1] ?? '';
    expect(text(key)).toContain('Last session low to high');
    expect(text(key)).toMatch(/close\s*$/);
    expect(text(key)).not.toMatch(/\bnow\b/);
  });
  it('still says now in a live session', () => {
    const key = /index-range-key[^>]*>(.*?)<\/small>/.exec(render(<IndexToday row={liveRow} prev={null} />))?.[1] ?? '';
    expect(text(key)).toContain('Today low to high');
    expect(text(key)).toMatch(/now\s*$/);
  });
});
