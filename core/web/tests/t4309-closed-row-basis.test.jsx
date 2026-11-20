// T-4309 item 1 (live review 20 Nov 2026): a closed trade row showed '-Rs 241.54 -0.8%' where the rupees are after charges and
// the percentage is the price move (-0.75%). The row now labels the percentage as the price move and says what each figure is.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ClosedRow} from '../components/trades/TradesList.jsx';

const row = {id: 'c1', name: 'PNBHOUSING Nov 1160 Call', net: -241.54, pct: -0.8, entry: 13.3, exit: 13.2, qty: 1300, word: 'lost',
  exit_at: '2026-11-19T10:10:00+05:30'};

describe('closed trade row', () => {
  it('says the percentage is the price move and the rupees are after charges', () => {
    const html = renderToStaticMarkup(<ClosedRow row={row} now={Date.parse('2026-11-20T04:00:00+05:30')} selected={false} onSelect={() => {}} />);
    const text = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
    expect(text).toMatch(/0\.8%\s*price/);
    expect(html).toContain('after charges');
    expect(html).toContain('before charges');
  });
});
