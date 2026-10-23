// T-1181: one alert rule module (alerts-fx.js) and one /monitor reader per tab (the shell's poll publishes to monitor-feed.js).
// SIMULATED payloads only.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import fx from '../components/alerts-global/fx.js';
import { criticalAlertKeys, isBannerEffect } from '../components/alerts-global/model.js';
import { monitorFeedSnapshot, publishMonitor, requestMonitor, resetMonitorFeed, setMonitorRequester } from '../components/alerts-global/monitor-feed.js';
import { POLL_PATHS } from '../components/dashboard/useDashboard.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (rel) => readFileSync(path.resolve(here, rel), 'utf8');

afterEach(() => resetMonitorFeed());

describe('one alert rule module', () => {
  it('the banner rule is the one in alerts-fx.js, not a copy in the shell model', () => {
    expect(isBannerEffect).toBe(fx.isBannerEffect);
    expect(fx.isBannerEffect({ severity: 'critical', visual: 'flash' })).toBe(true);
    expect(fx.isBannerEffect({ severity: 'warn', event: 'STOP_APPROACHING' })).toBe(true);
    expect(fx.isBannerEffect({ severity: 'critical', visual: 'none' })).toBe(false);
    expect(fx.isBannerEffect({ severity: 'good', event: 'TARGET_HIT' })).toBe(false);
    // No local banner predicate: neither half of the alerts-fx rule (visual 'none' suppresses; critical or stop approaching
    // shows). The ack body's severity -> tier field mapping is wire format, not the banner rule.
    const model = read('../components/alerts-global/model.js');
    expect(model).not.toMatch(/visual\s*!==?\s*'none'/);
    expect(model).not.toMatch(/severity\s*===?\s*'critical'\s*\|\||\|\|\s*[\w.]*severity\s*===?\s*'critical'/);
    expect(model).toMatch(/isBannerEffect = fx\.isBannerEffect/);
  });

  it('criticalAlertKeys names the CRITICAL-tier alerts the Dashboard counts', () => {
    expect(criticalAlertKeys({ alerts: [{ event_id: 'a1', tier: 'CRITICAL' }, { event_id: 'a2', tier: 'info' }, { tier: 'critical' }] }))
      .toEqual(['a1']);
    expect(criticalAlertKeys(null)).toEqual([]);
  });
});

describe('one /monitor reader per tab', () => {
  it('the Dashboard reads the full monitor through its own query key; the shell owns acknowledgements', () => {
    expect(Object.values(POLL_PATHS).some((p) => /\/monitor|\/alerts\/acks/.test(p))).toBe(false);
    const hook = read('../components/dashboard/useDashboard.js').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
    expect(hook).toMatch(/key: \['orchestrator', DASHBOARD_MONITOR_PATH\]/);   // the shared live-query key is the endpoint path
    expect(hook).toMatch(/DASHBOARD_MONITOR_PATH/);
    // T-1399: the Dashboard no longer shows alerts, so it reads no acknowledgement state; the Alert box does (one reader)
    expect(hook).not.toMatch(/useMonitorFeed|\/alerts\/acks/);
    expect(read('../components/alerts-global/AlertBox.jsx')).toMatch(/useMonitorFeed\(\)/);
  });

  it('the feed keeps the last payload on a failed poll and forwards an early-read request to the shell poll', () => {
    const shellPoll = vi.fn();
    setMonitorRequester(shellPoll);
    publishMonitor({ data: { as_of: 'x' }, at: 1000, acks: { acks: [{ key: 'a1', acked: true }] } });
    publishMonitor({ error: 'unavailable' });
    expect(monitorFeedSnapshot()).toMatchObject({ data: { as_of: 'x' }, at: 1000, error: 'unavailable', acks: { acks: [{ key: 'a1', acked: true }] } });
    requestMonitor();
    expect(shellPoll).toHaveBeenCalledTimes(1);
    setMonitorRequester(null);
    expect(() => requestMonitor()).not.toThrow();
  });

  it('only the shell hook fetches the monitor path', () => {
    const shell = read('../components/alerts-global/useGlobalAlerts.js');
    expect(shell).toMatch(/publishMonitor\(/);
    expect(shell).toMatch(/MONITOR_PATH/);
    expect(shell).toMatch(/readAlertsView/);
  });
});
