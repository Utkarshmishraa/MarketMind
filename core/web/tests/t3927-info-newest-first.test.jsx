// T-3927 (live 17 Nov 2026, Ideas click audit): the Info band read 46m, 2h, 46m, 1h, ... (rows that share a reason were
// gathered under the first one, pulling old rows up) and drew all 185 rows (19,000 px). Now Info keeps the served
// newest-first order (core/ideas/desk_view.py rank) and draws a short first page with "Show more", always far enough to
// hold the selected row; Watch still groups rows that wait for the same open. Fails on the old code. SIMULATED rows.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.useFakeTimers();
vi.setSystemTime(new Date('2026-11-17T12:00:00+05:30'));

import {BAND_PAGE, bandPage, groupByReason} from '../components/desk/desk-view-model.js';
import DeskRows from '../components/desk/DeskRows.jsx';

const OI = 'Not alerted: OI 25 lots (min 250)';
const row = (i, why, band = 'info') => ({key: `lane:${i}`, band, group: 'stock_option', kind: 'setup', status: 'Not alerted',
  label: `Buy STOCK${i} DEC 100 CE (SIMULATED)`, numbers: [], why, at: `2026-11-17T${String(11 - Math.floor(i / 60)).padStart(2, '0')}:${String(59 - (i % 60)).padStart(2, '0')}:00+05:30`});

describe('Info: newest first, a page at a time', () => {
  it('never gathers Info rows by reason, so the served order stands', () => {
    const rows = [row(0, OI), row(1, 'Not alerted: spread 1.2% (max 1%)'), row(2, OI)];
    expect(groupByReason(rows).map(g => g.rows.map(r => r.key))).toEqual([['lane:0'], ['lane:1'], ['lane:2']]);   // old: 0 and 2 together
    const waits = [row(0, 'Waits for Wed 18 Nov open', 'watch'), row(1, 'Waits for Wed 18 Nov open', 'watch')];
    expect(groupByReason(waits)).toHaveLength(1);   // Watch still groups what waits for the same open
  });
  it('draws a first page with Show more, and always the selected row', () => {
    const rows = Array.from({length: 60}, (_, i) => row(i, OI));
    expect(bandPage(rows, 1).rows).toHaveLength(BAND_PAGE);
    expect(bandPage(rows, 2).rows).toHaveLength(2 * BAND_PAGE);
    expect(bandPage(rows, 1, 'lane:40').rows.at(-1).key).toBe('lane:40');
    const html = renderToStaticMarkup(<DeskRows sections={[{id: 'info', title: 'Info', open: true, rows}]} now={Date.now()} selected={null} onSelect={() => {}} />);
    expect(html.match(/data-testid="desk-row"/g)).toHaveLength(BAND_PAGE);   // old: 60
    expect(html).toContain(`Show ${BAND_PAGE} more of ${60 - BAND_PAGE}`);
  });
});
