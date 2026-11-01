import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

// T-1935: desk-review.js kept view builders no screen drew (the old Desk's Paper, Scanner, Indicators, Signal engine,
// Operations and Diagnostics audit panels, the closed-trade Review card, plus helpers only they used). They are deleted; the Review keeps the views the
// React Desk and the Backtest pages read (desk-core.js REVIEW.*).
const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');

const RETIRED = ['paperView', 'paperIdeasUrl', 'paperIdeaTime', 'paperLedgerHref', 'scannerView', 'scannerFail', 'SCAN_FILTERS',
  'SCAN_NOTE', 'indicatorsView', 'engineView', 'ENGINE_DOWN', 'OBSERVED_FAIL', 'observedHitRateLines', 'releaseView',
  'serviceHealthView', 'batchHealthView', 'servicePerfView', 'OPS_BATCH', 'auditView', 'decisionWord', 'isEntryAlert',
  'entryAlertsView', 'flawOutcome', 'FLAW_TITLES', 'FLAW_KIND', 'shownAs', 'closedTrackerReview', 'contractName',
  'summaryView',   // T-2507: Review > Today is the ideas' outcomes only (design 8.6)
  'outcomesFail', 'quietFail'];   // T-2558: a failed Review read is the shared ReadError (components/ui/ReadError)
const DRAWN = ['SECTIONS', 'sectionFromSearch', 'outcomesView', 'quietView', 'flawsView', 'candidatesView',
  'CANDIDATE_TEXT', 'alertsView', 'alertsCsvHref', 'watchingView', 'testDayView', 'testDaySteps', 'testDayLatest', 'testDayNoRun',
  'testDayBanner', 'TEST_DAY_TEXT', 'REPLAY_TFS', 'REPLAY_TEXT', 'replayDefaultDate', 'replayBars', 'replayDetail', 'replaySummary'];

describe('desk-review.js retired views (T-1935)', () => {
  it('no longer exports the views nothing draws', () => {
    expect(RETIRED.filter(name => name in REVIEW)).toEqual([]);
  });
  it('still exports every view a screen reads', () => {
    expect(DRAWN.filter(name => !(name in REVIEW))).toEqual([]);
  });
});
