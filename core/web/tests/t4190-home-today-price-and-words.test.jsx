// T-4190 / T-4192 (session check A, 19 Nov 2026, Home and Charts). Home 'X today' card: the big number on the day line
// stayed at the last five-minute close read at page load (Midcap NIFTY 14,128.0 from 11:08 to 11:10) while the strip and
// the card's own 'From the open' moved to 14,108.35; it now ends at the live price the quote poll serves. Charts mood
// card: an ISO date '(2026-11-20)' in every Overnight cue line is said as a day. Home at 390 px: the folded-tiles badge
// said a bare '+2' above the Sectors tile; it now says '+2 more'. SIMULATED rows, no clock. Each fails on the old code.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {IndexDayLine} from '../components/dashboard/IndexSpark.jsx';
import {IndexToday} from '../components/dashboard/parts.jsx';
import {KpiCard} from '../components/ui/KpiStrip';
import {DrawerProvider} from '../components/ui/Drawer';
import {inWords, partRows} from '../components/mood/mood-model.js';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const closes = [14090.0, 14110.5, 14128.0];   // the five-minute closes read at page load; the last is 14,128.0

describe('T-4190: the day line ends at the live price', () => {
  it('the end value follows the quote poll, not the last five-minute close read earlier', () => {
    const frozen = renderToStaticMarkup(<IndexDayLine symbol="MIDCPNIFTY" closes={closes} previous={14000} className="c" />);
    expect(text(frozen)).toContain('14,128.0');
    const live = renderToStaticMarkup(<IndexDayLine symbol="MIDCPNIFTY" closes={closes} previous={14000} price={14108.5} className="c" />);
    expect(text(live)).toContain('14,108.5');
    expect(text(live)).not.toContain('14,128.0');    // old code: 14,128.0 for as long as the page stayed open
    expect(live).toContain('data-points="4"');
  });
  it('the card draws its row\'s last price at the end of the line', () => {
    const row = {symbol: 'MIDCPNIFTY', last: 14108.5, previous_close: 14000, low: 14050, high: 14150, open: 14080, name: 'Midcap NIFTY'};
    const phase = {id: 'SESSION'};
    const html = renderToStaticMarkup(<IndexToday row={row} phase={phase} spark={closes} can={false} />);
    expect(text(html)).toContain('14,108.5');
    expect(text(html)).not.toContain('14,128.0');
    const next = renderToStaticMarkup(<IndexToday row={{...row, last: 14095.0}} phase={phase} spark={closes} can={false} />);
    expect(text(next)).toContain('14,095.0');          // it keeps following the poll
  });
  it('a line of fewer than two closes stays empty (no invented line from one price)', () => {
    const html = renderToStaticMarkup(<IndexDayLine symbol="MIDCPNIFTY" closes={[14100]} previous={14000} price={14108.5} className="c" />);
    expect(html).not.toContain('idx-spark-end');
  });
});

describe('T-4192: words, not codes, on the Charts mood card and the phone tiles', () => {
  it('an ISO date in a cue line is a day in words', () => {
    expect(inWords('the GIFT NIFTY estimate is now of the next open (2026-11-20); today\'s pre-open estimate')).toBe(
      'the GIFT NIFTY estimate is now of the next open (Fri 20 Nov); today\'s pre-open estimate');
    expect(inWords('no date here')).toBe('no date here');
    const rows = partRows({parts: [{key: 'cues', name: 'Overnight cues', reading: null, reason: 'the GIFT NIFTY estimate is now of the next open (2026-11-20)'}]});
    expect(rows[0].sentence).toContain('(Fri 20 Nov)');
    expect(rows[0].sentence).not.toMatch(/\d{4}-\d{2}-\d{2}/);
  });
  it('the folded-tiles badge says what it counts', () => {
    const kpi = {id: 'sectors', label: 'Sectors up', value: '1', unit: 'of 1'};
    const html = renderToStaticMarkup(<DrawerProvider><KpiCard kpi={kpi} now={0} extra={[{id: 'a', label: 'Next event'}, {id: 'b', label: 'News on your trades'}]} /></DrawerProvider>);
    expect(text(html)).toContain('+2 more');
    expect(text(html)).not.toMatch(/\+2(?! more)/);
  });
});
