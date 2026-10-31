import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ResearchOperationsView, runResearchScan, serviceHealthLines} from '../components/system/ResearchOperations';

const now = Date.parse('2026-10-08T11:41:58+05:30');
const props = {now, scan: {data: {running: false, progressPct: 0}, at: now},
  health: {data: {server: 'healthy'}, at: now}, ideas: {data: {test_mode: {active: true, enabled: true, label: 'SIMULATED replay'}}}};

describe('Session research tools', () => {
  it('starts each existing scan once with the existing stock-universe limit', async () => {
    const trigger = vi.fn().mockResolvedValue({started: true});
    const post = vi.fn().mockResolvedValue({ok: true});
    await runResearchScan(trigger, post);
    expect(trigger).toHaveBeenCalledTimes(1);
    expect(trigger).toHaveBeenCalledWith({forceUniverseRefresh: false, maxSymbols: 50});
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith(expect.stringMatching(/\/api\/orchestrator\/ideas\/scan$/), {method: 'POST'});
  });
  it('reports a rejected idea scan', async () => {
    await expect(runResearchScan(vi.fn().mockResolvedValue({}), vi.fn().mockResolvedValue({ok: false}))).rejects.toThrow('Research scan rejected');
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
