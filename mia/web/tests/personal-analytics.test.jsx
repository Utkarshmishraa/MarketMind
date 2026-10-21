import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { EquityChart } from '../components/personal/EquityChart.jsx';
import { metricText, outcomeLabel } from '../lib/personal-trades';

// SIMULATED fixtures (not live data) in the Tracker's response shapes. T-1198: the v1 KPI strip, closed table and
// Performance section are retired; the outcome wording, metric text and the equity curve (used by Performance) stay.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const LOW = { value: null, n: 4, reason: 'LOW_SAMPLE', min_n: 20 };
const EQUITY = [{ at: '2026-10-01T05:00:00Z', equity: 500, drawdown: 0, id: 'a' }, { at: '2026-10-01T06:00:00Z', equity: 300, drawdown: -200, id: 'b' },
  { at: '2026-10-02T05:00:00Z', equity: 0, drawdown: -500, id: 'c' }];

describe('outcome and metric wording', () => {
  it('says "No stop set" with the reason, never a level', () => {
    const o = outcomeLabel({ outcome: 'NO_STOP_RECORDED', no_stop_reason: 'opened and closed between two Tracker reads' });
    expect(o).toMatchObject({ label: 'No stop set', noStop: true });
    expect(o.title).toContain('between two Tracker reads');
    expect(outcomeLabel({ outcome: 'NEITHER', stop_source: 'USER' }).label).toBe('Neither level hit (your stop)');
  });
  it('never shows a metric without its sample', () => {
    expect(metricText(LOW).value).toBe('—');
  });
});

describe('equity curve', () => {
  it('draws realised net equity with the drawdown band and a table fallback', () => {
    const html = renderToStaticMarkup(<EquityChart points={EQUITY} />);
    expect(html).toContain('aria-label="Realised net equity over 3 trades');
    expect(text(html)).toContain('n=3');
  });
  it('refuses a curve below 2 trades', () => {
    expect(text(renderToStaticMarkup(<EquityChart points={[]} />))).toContain('needs at least 2 closed trades');
  });
});
