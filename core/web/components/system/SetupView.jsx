'use client';
// System › Settings (T-3409, owner 12 Nov 2026: "consolidate the System pages"): what MarketMind is set to and what it
// keeps, on one page instead of three tabs (Strategies, Settings, Storage). Three prepared reads, each its own part:
//   KPI strip   Lane now · Alerts · Not alerted · NIFTY regime · Backups · Data drive (./setup-model.js)
//   cards       act now first: the options lane (Lane now, Collector and coverage, Data freshness, NIFTY regime,
//               Scenarios, Experimental and approved, Capacity, Research results), Every setting (the AI's are on the
//               AI page). UI refinement ST5 (review of 16 Nov 2026): the stores and backups are System › Health's.
// Old addresses (?view=strategies, settings) land here on their card (#strategy-now, #settings).
// Writes only what the owner presses on Every setting (a limit or a live switch). Places, modifies or cancels no order.
import {PageLayout} from '@/components/ui';
import {useCardAnchor} from '@/components/ui/card-anchor';
import {byUrgency} from '@/lib/urgency';
import {useChannelPairCard} from './ChannelPairCard';
import {useCalibrationCard, useSettingsCard} from './SettingsCards';
import {useStrategiesCards} from './StrategiesCards';
import {setupKpis} from './setup-model';
import styles from './SystemScreens.module.css';

export default function SetupView() {
  const lane = useStrategiesCards();
  const settings = useSettingsCard('rest');
  const calibration = useCalibrationCard();   // T-3751 (1)
  const pair = useChannelPairCard();   // T-4238: pairs the Chrome extension that reads the studied channel (owner only)
  const kpis = setupKpis(lane.kpis);
  const cards = byUrgency([...lane.cards, settings, calibration, pair], c => c.urgency);
  useCardAnchor(cards.length);   // tries again as more cards arrive, until the named one is drawn
  return <main className={styles.screen} data-page="system-setup" data-system-view="setup">
    <h1 className="ui-sr">System · Settings</h1>
    <PageLayout label="System · Settings" kpis={kpis} cards={cards} top={lane.top} />
  </main>;
}
