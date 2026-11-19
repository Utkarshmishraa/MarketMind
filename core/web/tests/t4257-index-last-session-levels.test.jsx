// T-4257 (owner review 20 Nov 2026, market closed): the Home index tile of a last-session row read "Low (last session) —" and
// "High (last session) —" although the row itself carries last_session.high and low. The plan's pdh / pdl stay the first source;
// the row's own last session is the second; a dash only when neither is served.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {IndexToday} from '../components/dashboard/parts';

const row = {symbol: 'NIFTY', last: 25514.3, previous_close: 25227.95, move_label: 'Thu 19 Nov', last_session: {high: 25514.3, low: 25104.8}};
const tile = html => {
  const m = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
  return {low: /Low \(last session\) ([^ ]+)/.exec(m)?.[1], high: /High \(last session\) ([^ ]+)/.exec(m)?.[1]};
};

describe('Home index tile of a last-session row', () => {
  it('shows the row\'s own last session high and low when the plan serves none', () => {
    const t = tile(render(<IndexToday row={row} prev={{high: null, low: null, text: 'not available'}} />));
    expect(t.low).toBe('25,104.80');
    expect(t.high).toBe('25,514.30');
  });
  it('prefers the plan\'s previous-day levels when it serves them', () => {
    const t = tile(render(<IndexToday row={row} prev={{high: 25600, low: 25000, text: 'yesterday 25,000.00-25,600.00'}} />));
    expect(t.low).toBe('25,000.00');
    expect(t.high).toBe('25,600.00');
  });
  it('keeps the dash when neither source has the levels', () => {
    const t = tile(render(<IndexToday row={{...row, last_session: undefined}} prev={null} />));
    expect(t.low).toBe('\u2014');
    expect(t.high).toBe('\u2014');
  });
});
