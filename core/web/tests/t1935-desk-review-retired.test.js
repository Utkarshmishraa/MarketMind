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
  'outcomesFail', 'quietFail',   // T-2558: a failed Review read is the shared ReadError (components/ui/ReadError)
  'candidatesView', 'CANDIDATE_TEXT',   // 8 Nov 2026: the tuning-candidate search had no producer
  'HOMES', 'sectionFromSearch',   // T-3266: the old Desk's Review homes and its ?section= reader went with it
  // T-3266 round 4: the old Desk Review's own views (no page draws them since the Desk is one prepared read)
  'SECTIONS', 'outcomesView', 'quietView', 'alertsView', 'alertsCsvHref', 'watchingView', 'testDaySteps', 'testDayLatest',
  'testDayNoRun', 'testDayBanner', 'dayStoryView', 'outcomeExitLines', 'counterfactualSummary', 'spanText'];
const DRAWN = ['momentHref', 'flawsView', 'testDayView', 'TEST_DAY_TEXT'];   // T-3266: what the Backtest pages still read

describe('desk-review.js retired views (T-1935)', () => {
  it('no longer exports the views nothing draws', () => {
    expect(RETIRED.filter(name => name in REVIEW)).toEqual([]);
  });
  it('still exports every view a screen reads', () => {
    expect(DRAWN.filter(name => !(name in REVIEW))).toEqual([]);
  });
});
