import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

// T-1116: a PDH breakout confirmed on a closed bar keeps its tag for the day; the Desk scanner said "Breakout PDH" after the
// price fell back below PDH. The signal engine now sends level_state, and the row says "Broke PDH earlier".
const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');

const row = (ltp, state) => ({symbol: 'SBIN', ltp, pdh: 100, pdl: 90, change_pct: 1.2, tag: 'BREAKOUT_PDH', tags: ['BREAKOUT_PDH'],
  level_state: {pdh: state, pdl: null}});
const cells = view => JSON.stringify(view);

describe('scanner tag after a breakout (T-1116)', () => {
  it('back inside the range: "Broke PDH earlier"; still above: "Breakout PDH"', () => {
    const data = {as_of: '2026-10-23T05:00:00Z', rising: [row(99, 'BROKE_EARLIER')], falling: [], counts: {}};
    expect(cells(REVIEW.scannerView(data, 'all'))).toContain('Broke PDH earlier');
    const above = {...data, rising: [row(101, 'BEYOND')]};
    expect(cells(REVIEW.scannerView(above, 'all'))).toContain('Breakout PDH');
    expect(cells(REVIEW.scannerView(above, 'all'))).not.toContain('earlier');
  });
});
