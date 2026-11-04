'use client';
// T-1923 slice 2: the Desk's replay-only alert analysis and recorded tuning candidates live with Backtest research.
// Keep the existing read/model/render components and load them only when this tab is selected.
// T-2491: on the one layout (two cards, the REPLAY label on each) instead of a page of its own headings.
import {PageLayout} from '@/components/ui';
import {DeskLiveProvider} from '@/components/desk/DeskLive';
import {AlertCandidates, AlertFlaws} from './AlertReviewSections';
import styles from './BacktestScreens.module.css';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';

export default function BacktestAlertReview() {
  const replay = provenanceLabel('REPLAY / SIMULATED', 'paper');   // T-2642 Part 8: recorded sessions, one label per card
  const cards = [
    {id: 'flaws', title: 'Alert flaws & tuning', urgency: 'info', provenance: replay, w: 2, body: <section aria-label="Alert flaws & tuning"><AlertFlaws /></section>,
      footer: 'Recorded sessions only · no live change', detail: <p className={styles.line}>Recorded sessions only; nothing here changes a live rule.</p>},
    {id: 'candidates', title: 'Tuning candidates', urgency: 'info', provenance: replay, body: <section aria-label="Tuning candidates"><AlertCandidates /></section>},
  ];
  return <DeskLiveProvider value={{readOnly: false}}>
    <main className={styles.screen} data-page="backtest-alert-review" data-testid="backtest-alert-review">
      <h1 className="ui-sr">Backtest · Alert tuning</h1>
      <PageLayout label="Backtest · Tuning" cards={cards} />
    </main>
  </DeskLiveProvider>;
}
