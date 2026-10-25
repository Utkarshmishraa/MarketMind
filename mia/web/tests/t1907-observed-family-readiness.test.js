import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');

describe('signal family readiness wording (T-1907)', () => {
  it('shows the server counts and plain reasons without exposing config codes or paths', () => {
    const lines = REVIEW.observedHitRateLines({observed_hit_rate: {all_sessions: {n: 0}, session: {n: 0}}, readiness: {families: {
      STAGED_BREAKOUT: {results: 19, hit_rate: 0.421, verdict: null, owner_switch: false, trackable: false,
        missing: ['needs 20 recorded results (has 19)', 'no measured backtest verdict (family_basis.yaml status: UNPROVEN)', 'owner switch off (ideas.yaml monitoring.link.engine_families_trackable)']},
      INTRADAY_BREAKOUT: {results: 20, hit_rate: 0.6, verdict: 'MEASURED_ABOVE_CHANCE', owner_switch: true, trackable: true, missing: []},
    }}});
    const familyLines = lines.slice(4);
    expect(familyLines[0]).toMatchObject({k: 'Intraday Breakout readiness'});
    expect(familyLines[0].v).toContain('20 recorded results · hit rate 60% · backtest above chance · owner switch on · ready for tracking');
    expect(familyLines[1].v).toContain('19 recorded results · hit rate 42% · backtest not measured · owner switch off · not ready to track: needs 20 recorded results (has 19); no measured backtest verdict; owner switch is off');
    expect(familyLines[1].v).not.toMatch(/family_basis\.yaml|ideas\.yaml|UNPROVEN|MEASURED_/);
    expect(lines[3].v).toContain('Read only');
  });
});
