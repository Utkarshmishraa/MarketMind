// R11-26 (T-2721): the alert box's poll footer reads its IST clock from lib/ist-format.js (no own formatter), same text.
import {describe, expect, it} from 'vitest';
import {checkedView} from '../components/alerts-global/alert-box.js';

describe('R11-26 alert box clock from the shared IST format', () => {
  it('"Checked 00:05:07 · 2 s" at the IST day boundary, 24-hour, with seconds', () => {
    const at = Date.parse('2026-10-16T18:35:07Z');   // 00:05:07 IST
    expect(checkedView(at, at + 2000, 15000)).toEqual({text: 'Checked 00:05:07 · 2 s', stale: false});
  });
  it('an afternoon read stays 24-hour, never am/pm', () => {
    const at = Date.parse('2026-11-04T09:33:46Z');   // 15:03:46 IST
    expect(checkedView(at, at + 61000, 15000)).toEqual({text: 'Checked 15:03:46 · 1 min', stale: true});
  });
});
