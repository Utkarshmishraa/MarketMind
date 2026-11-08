'use client';
// T-1923 slice 2: the Desk's replay-only alert analysis and recorded tuning candidates live with Backtest research.
// Keep the existing read/model/render components and load them only when this tab is selected.
// T-2491: on the one layout (cards, the REPLAY label on each) instead of a page of its own headings.
// Owner 4 Nov 2026 ("the tuning page shows a list on the left with infinite scroll and the other side is completely
// empty; what are these cards, how do they work; how is our tuning going"): the page fills its columns (CardGrid fill)
// with four cards: Tuning so far (the summary: nights, variants tried, best with test-year stability, decisions, the
// studies' verdicts, nothing applied to live cards), Alert flaws (bounded: the first layout.json tuning.flawsInCard,
// all of them in the drawer), Tuning candidates, and the nightly Research loop (moved here from Idea types: all tuning
// on one tab). Every card has its one-line help ("?" in its head, first line of its drawer).
import {PageLayout} from '@/components/ui';
import {DeskLiveProvider} from '@/components/backtesting/DeskLive';
import {LAYOUT} from '@/lib/ui-layout.js';
import {AlertCandidates, AlertFlaws, useAlertCandidates} from './AlertReviewSections';
import {useResearchLoopCard} from './ResearchLoop';
import {useResearchRulesCard} from './ResearchRules';
import {useTuningSoFarCard} from './TuningProgress';
import styles from './BacktestScreens.module.css';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';

export const TUNING_CARD_HELP = Object.freeze({
  flaws: 'Recorded alerts checked for known flaws, worst first: how often alerts with each flaw hit target 1 before the stop on paper, against alerts without it.',
  candidates: 'One-setting changes the nightly alert search found that beat today\'s rules on the holdout; you approve or reject each.',
  research: 'Each night the loop retunes every idea type on past data, checks live paper against it and proposes changes for you.',
});

export default function BacktestAlertReview() {
  const replay = provenanceLabel('REPLAY / SIMULATED', 'paper');   // T-2642 Part 8: recorded sessions, one label per card
  const tuning = useTuningSoFarCard();
  const research = useResearchLoopCard();
  const rules = useResearchRulesCard();   // T-3231: the research rule library, its tiers and where it fired today
  // Owner 5 Nov 2026: the flaws card is one column of compact rows (layout.json tuning.flawsW); with no candidate
  // waiting there is no Tuning candidates card (it stood as a tall empty column): the flaws card ends "None waiting"
  const candidates = useAlertCandidates();
  const cards = [
    tuning,
    {id: 'flaws', title: 'Alert flaws', urgency: 'info', provenance: replay, w: LAYOUT.tuning.flawsW, help: TUNING_CARD_HELP.flaws,
      body: <section aria-label="Alert flaws"><AlertFlaws limit={LAYOUT.tuning.flawsInCard} candidatesNone={candidates.none} /></section>,
      footer: 'Recorded sessions only · no live change', detail: <><p className={styles.line}>Recorded sessions only; nothing here changes a live rule.</p><AlertFlaws /></>},
    candidates.none ? null : {id: 'candidates', title: 'Tuning candidates', urgency: candidates.view?.cards.length ? 'watch' : 'info', provenance: replay, help: TUNING_CARD_HELP.candidates,
      body: <section aria-label="Tuning candidates"><AlertCandidates /></section>},
    research ? {...research, help: TUNING_CARD_HELP.research} : null,
    rules,
  ].filter(Boolean);
  return <DeskLiveProvider value={{readOnly: false}}>
    <main className={styles.screen} data-page="backtest-alert-review" data-testid="backtest-alert-review">
      <h1 className="ui-sr">Backtest · Alert tuning</h1>
      <PageLayout label="Backtest · Tuning" cards={cards} fill />
    </main>
  </DeskLiveProvider>;
}
