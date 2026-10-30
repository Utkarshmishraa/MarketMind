import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {NetKpi} from '../components/personal/Performance.jsx';
import {readCard, sourceTypeLabel} from '../components/ai/ai-screens';
import {breadthFor} from '../components/market-insight/Questions.jsx';
import {sessionPoints, timelineSeries} from '../components/market-insight/OiAnalyticsTab.jsx';
import {BOARD_AI_ON} from './e2e/support/ops-board-fixture';

describe('T-2325 live 23 Oct data models', () => {
  it('shows partial net P&L with the same 99-of-100 coverage as the browser fixture', () => {
    const html = renderToStaticMarkup(<NetKpi metric={{
      value: null, n: 99, n_missing_costs: 1, partial_value: -12345.5,
    }} />);
    expect(html).toContain('₹12,345');
    expect(html).toContain('99 of 100 trades with charges');
    expect(html).toContain('1 without charges not counted');
    expect(html).not.toContain('—');
  });

  it('labels each Knowledge source count with the browser fixture values', () => {
    const ai = {...BOARD_AI_ON.ai, knowledge: {
      ...(BOARD_AI_ON.ai.knowledge || {}),
      source_types: [
        {sourceType: 'news', count: 14343},
        {sourceType: 'orchestrator_evidence', count: 4521},
        {sourceType: 'market_event', count: 37},
      ],
    }};
    const read = readCard(ai);
    expect(read.rows).toEqual([
      {label: 'News', value: '14,343'},
      {label: 'Desk evidence', value: '4,521'},
      {label: 'Market events', value: '37'},
    ]);
  });

  it('T-2493: news and market_news (the older stored name) are one "News" row, their counts added', () => {
    expect(sourceTypeLabel('news')).toBe('News');
    expect(sourceTypeLabel('market_news')).toBe('News');
    const ai = {...BOARD_AI_ON.ai, knowledge: {...(BOARD_AI_ON.ai.knowledge || {}), source_types: [
      {sourceType: 'market_news', count: 1200}, {sourceType: 'orchestrator_decision', count: 9}, {sourceType: 'news', count: 300}]}};
    expect(readCard(ai).rows).toEqual([{label: 'News', value: '1,500'}, {label: 'Desk decisions', value: '9'}]);
  });

  it('keeps the single NIFTY breadth off BANKNIFTY', () => {
    const breadth = {advances: 31, declines: 19};
    expect(breadthFor('BANKNIFTY', breadth)).toBeNull();
    expect(breadthFor('NIFTY', breadth)).toEqual(breadth);
  });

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
