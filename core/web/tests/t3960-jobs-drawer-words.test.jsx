// T-3960: System › Health, the Jobs drawer said 'Failed jobs (24 h) 6' beside '1 job failed': the server's figure counts
// every failed RUN in 24 h (retries and re-runs each count), the jobs line counts jobs whose latest run failed. The drawer
// now names the figure for what it counts, prints plain labels (no 5xx / Throughput / RSS / one core), says served codes
// and ISO days in words, and puts Restart after the state and figures. SIMULATED board card; behaviour only.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {mapSystemCard} from '../components/system/board-model';
import {serviceCards} from '../components/system/system-screens';
import {ServiceRowDrawer, serviceRow} from '../components/system/ServiceCards';

const JOBS = {id: 'jobs', label: 'Jobs', service: 'BATCH_SCHEDULER', health: 'WARN', degrading: false, degrading_reasons: [],
  p50_ms: null, p95_ms: null, rate_5xx: 0, throughput_per_min: 0, cpu_percent: 1.5, rss_bytes: 2 ** 30, restarts_24h: 0,
  batch_failures_24h: 6, message: '1 job(s) failed (mood_history); 60 of 61 jobs done, newest session 2026-11-16', sparkline: []};
const text = (html) => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

describe('the Jobs drawer words', () => {
  it('the 24 h figure is named as failed runs, not failed jobs', () => {
    const failures = mapSystemCard(JOBS).stats.find((s) => s.key === 'failures');
    expect(failures.label).toMatch(/runs/i);
    expect(failures.label).not.toMatch(/failed jobs/i);
    expect(failures.value).toBe('6');
  });
  it('figure labels in plain words', () => {
    const shown = mapSystemCard(JOBS).stats.map((s) => `${s.label}${s.unit ? ` (${s.unit})` : ''} ${s.value ?? ''}`).join(' | ');
    expect(shown).not.toMatch(/5xx|Throughput|RSS|\(one core\)|\(\/min\)/);
    expect(shown).toContain('1.5 % of one core');
  });
  it('the served sentence says codes and days in words', () => {
    const [svc] = serviceCards({cards: [JOBS]});
    expect(svc.message).not.toMatch(/mood_history|2026-11-16/);
    expect(svc.message).toContain('mood history');
  });
  it('Restart comes after the state and figures', () => {
    const [svc] = serviceCards({cards: [JOBS]});
    const row = serviceRow(svc, {panel: {name: 'jobs'}});
    const html = render(<ServiceRowDrawer row={row} svc={svc} />);
    const restart = html.indexOf('data-testid="restart-open-jobs"');
    expect(restart).toBeGreaterThan(html.indexOf('data-testid="system-detail-jobs"'));
    expect(text(html)).not.toContain('2026-11-16');
  });
});
