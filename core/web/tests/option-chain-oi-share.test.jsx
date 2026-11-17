import { describe, expect, it } from 'vitest';
import { oiShareText } from '@/components/market-insight/OiAnalyticsTab';

describe('Option chain: OI share tile', () => {
  it('says the two shares only when both figures are there', () => {
    expect(oiShareText({ call_writer_pressure_pct: 54, put_writer_pressure_pct: 46 })).toBe('calls 54 % : puts 46 %');
  });
  it('never prints "undefined" when the OI payload has no figures', () => {
    for (const p of [undefined, null, {}, { call_writer_pressure_pct: 54 }, { call_writer_pressure_pct: null, put_writer_pressure_pct: 46 }]) {
      expect(oiShareText(p)).toBe('');
    }
  });
});
