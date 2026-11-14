import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ResearchOperationsView, runResearchScan, serviceHealthLines} from '../components/system/ResearchOperations';
import {RESEARCH_SCAN_STATUS_PATH, researchScanStatus} from '../components/dashboard/useDashboardData';

const now = Date.parse('2026-10-08T11:41:58+05:30');
const props = {now, scan: {data: {running: false, progressPct: 0}, at: now},
  health: {data: {server: 'healthy'}, at: now}, ideas: {data: {test_mode: {active: true, enabled: true, label: 'SIMULATED replay'}}}};

describe('Session research tools', () => {
  it('T-3610: starts the ideas scan once (the retired broker ticker scan is not called)', async () => {
    const post = vi.fn().mockResolvedValue({ok: true});
    await runResearchScan(post);
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith(expect.stringMatching(/\/api\/ideas\/list\/scan$/), {method: 'POST'});
    expect(post.mock.calls[0][0]).not.toContain('tickers');
  });
  it('reports a rejected idea scan', async () => {
    await expect(runResearchScan(vi.fn().mockResolvedValue({ok: false}))).rejects.toThrow('Research scan rejected');
  });
  it('T-3610: reads the scan progress from the ideas service state (done of total)', () => {
    expect(RESEARCH_SCAN_STATUS_PATH).toBe('/api/ideas/list/status');
    expect(researchScanStatus({state: 'RUNNING', phase: 'DAILY_BARS', done: 50, total: 200}))
      .toEqual({running: true, symbolsProcessed: 50, symbolsTotal: 200, progressPct: 25});
    expect(researchScanStatus({state: 'IDLE', done: 0, total: 0})).toEqual({running: false, symbolsProcessed: null, symbolsTotal: null, progressPct: null});
    expect(researchScanStatus(null).running).toBe(false);
    const html = renderToStaticMarkup(<ResearchOperationsView {...props}
      scan={{data: researchScanStatus({state: 'RUNNING', done: 50, total: 200}), at: now}} />);
    expect(html).toContain('Scanning 50/200');
    expect(html).toContain('25%');
  });
  it('keeps replay labelled but respects an explicitly inactive flag', () => {
    expect(renderToStaticMarkup(<ResearchOperationsView {...props} />)).toContain('Test mode');
    expect(renderToStaticMarkup(<ResearchOperationsView {...props} ideas={{data: {test_mode: {active: false, enabled: true}}}} />)).not.toContain('data-testid="replay-mode"');
  });
  it('never presents retained healthy states as current after a failed read', () => {
    const html = renderToStaticMarkup(<ResearchOperationsView {...props} health={{...props.health, error: true}} />);
    expect(html).not.toContain('data-service-state="healthy"');
    expect(html).toContain('refresh failed');
    expect(html).toContain('current states are unknown');
  });
  it('shows human service names and reasons supplied by the existing health response', () => {
    const html = renderToStaticMarkup(<ResearchOperationsView {...props} health={{data: {
      platform: 'degraded', required: ['server', 'tracker', 'orchestrator'], server: 'healthy', tracker: 'healthy', orchestrator: 'healthy',
      zerodha: 'expired', zerodha_detail: 'Kite access token expired', insight: 'degraded', insight_detail: 'Kite token state: EXPIRED',
    }, at: now}} />);
    expect(html).toContain('MarketMind platform');
    expect(html).toContain('Market data');
    expect(html).toContain('Kite session: Kite access token expired');
    expect(html).toContain('Kite token state: EXPIRED');
    expect(html).not.toContain('<dt>server</dt>');
    expect(html).not.toContain('<dt>insight</dt>');
  });
});
