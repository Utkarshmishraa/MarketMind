// T-4216 (live 19 Nov 2026): a deploy no longer starts a backtest rebuild (batches.yaml loop.stale_rebuild.on_deploy
// false), so results built for older rules are "from the previous build", never "being rebuilt" or "rebuilt after the
// close". Fixed data, no pixels, no network.
import {describe, expect, it} from 'vitest';
import {runLine} from '../components/backtesting/view-model.js';
import {backtestStatus} from '../lib/ui-core/backtest-status';
import {batchAlertLines} from '../lib/batch-health';
import {backtestRow} from '../components/system/JobsCards.jsx';

const NOW = Date.parse('2026-11-19T16:30:00+05:30');
const BUILT = '2026-11-18T19:54:00+05:30';
const research = {state: 'OK', session: '2026-11-18'};

describe('T-4216: the Research header and the System rows name the previous build', () => {
  it('older rules and no running rebuild: the results are from the previous build', () => {
    const l = runLine({backtest: {state: 'OLDER_VERSION', rebuilding: false, finished_at: BUILT,
      freshness: {state: 'CURRENT', stale: false, rules: {state: 'CHANGED'}}}, research}, NOW);
    expect(l.text).toContain('Results are from the previous build, built Wed 18 Nov 19:54');
    expect(l.text).not.toMatch(/being rebuilt|rebuilt after/i);
    expect(l.word).not.toBe('Being rebuilt');
  });
  it('a rebuild that really runs is still said to be running', () => {
    const l = runLine({backtest: {state: 'OK', rebuilding: true, finished_at: BUILT, freshness: {state: 'CURRENT', stale: false}}, research}, NOW);
    expect(l.text).toContain('Results are being rebuilt (last built Wed 18 Nov 19:54)');
  });
  it('the banner sentence does not promise a rebuild after the close', () => {
    const s = backtestStatus({state: 'CURRENT', stale: false, rules: {state: 'CHANGED'}}, {now: NOW});
    expect(s.text).toMatch(/previous results are shown/);
    expect(s.text).not.toMatch(/after the close/);
  });
  it('System rows and alert reasons say previous build, not "rebuilt after the close"', () => {
    expect(backtestRow({backtest_results: {stale: true}}).sentence).not.toMatch(/after the close/);
    const lines = batchAlertLines({alerts: [{severity: 'WARNING', kind: 'BACKTEST_STALE', job: 'backtest_run'}], backtest_results: {stale: true}});
    expect(JSON.stringify(lines)).toContain('previous build');
    expect(JSON.stringify(lines)).not.toMatch(/rebuilt after the close/);
  });
});
