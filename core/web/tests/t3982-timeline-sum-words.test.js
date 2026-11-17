// T-3982: the OI timeline card says which strikes it sums. SIMULATED fixtures.
import {describe, expect, it} from 'vitest';
import {timelineSumWords} from '../components/market-insight/OiAnalyticsTab.jsx';
import * as F from './market-insight-fixtures.js';

describe('T-3982: the OI timeline says what it sums', () => {
  it('a fixed set named by its strikes; an older answer says the window moves', () => {
    expect(timelineSumWords([{time: '09:15', sum_low: 27700, sum_high: 28700, sum_strikes: 21}])).toBe('strikes 27700–28700, fixed for the day');
    expect(timelineSumWords(F.OI.timeline)).toBe('moving ATM ±20 window');
  });
});
