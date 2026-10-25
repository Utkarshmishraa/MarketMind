'use client';
// T-1923 slice 2: the Desk's replay-only alert analysis and recorded tuning candidates live with Backtest research.
// Keep the existing read/model/render components and load them only when this tab is selected.
import {DeskLiveProvider} from '@/components/desk/DeskLive';
import {PORTED} from '@/components/desk/ReviewSections';
import styles from './BacktestScreens.module.css';

export default function BacktestAlertReview() {
  const Flaws = PORTED.flaws;
  const Candidates = PORTED.candidates;
  return <DeskLiveProvider value={{readOnly: false}}>
    <main className={styles.screen} data-page="backtest-alert-review" data-testid="backtest-alert-review">
      <h1>Alert review</h1>
      <p className={styles.line}>Past alerts and tuning candidates from replay data. These results describe recorded sessions; they do not change live rules.</p>
      <section aria-labelledby="backtest-alert-flaws">
        <h2 id="backtest-alert-flaws">Alert flaws &amp; tuning</h2>
        <Flaws />
      </section>
      <section aria-labelledby="backtest-tuning-candidates">
        <h2 id="backtest-tuning-candidates">Tuning candidates</h2>
        <Candidates />
      </section>
    </main>
  </DeskLiveProvider>;
}
