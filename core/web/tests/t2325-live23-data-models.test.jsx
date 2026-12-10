import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {sessionPoints, timelineSeries} from '../components/market-insight/OiAnalyticsTab.jsx';
import {BOARD_AI_ON} from './e2e/support/ops-board-fixture';

describe('T-2325 live 23 Oct data models', () => {



  it('keeps one monotonic OI point per minute for the selected expiry', () => {
    const timeline = [];
    for (let m = 0; m < 30; m++) {
      const hh = 9 + Math.floor((16 + m) / 60), mm = (16 + m) % 60;
      const time = `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`;
      const timestamp = `2026-10-07T${time}:00+05:30`;
      timeline.push({time, timestamp, expiry: '2026-10-13', spot: 24980 + m,
        ce_oi: 61_000_000 + m * 20_000, pe_oi: 64_000_000 + m * 30_000,
        ce_oi_chg: m * 1000, pe_oi_chg: m * 2000, pcr: 1.05});
      timeline.push({time, timestamp, expiry: '2026-10-20', spot: 24980 + m,
        ce_oi: 9_000_000 + m * 5_000, pe_oi: 8_000_000 + m * 4_000,
        ce_oi_chg: m * 100, pe_oi_chg: m * 200, pcr: 0.9});
    }
    const shown = sessionPoints(timeline, '2026-10-13');
    const [calls] = timelineSeries(shown, 'total');
    expect(shown).toHaveLength(30);
    expect(shown.map(point => point.time)).toHaveLength(new Set(shown.map(point => point.time)).size);
    expect(calls).toHaveLength(30);
    expect(calls[0]).toBe(61_000_000);
    expect(calls.at(-1)).toBe(61_580_000);
    expect(calls.slice(1).every((value, i) => value - calls[i] === 20_000)).toBe(true);
  });
});
