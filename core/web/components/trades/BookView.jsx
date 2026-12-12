'use client';
// Owner 12 Dec 2026: Trades > Book: strategies and holdings in one place, so there is no hopping between pages.
import StrategiesView from './strategies/StrategiesView';
import PortfolioPage from '@/components/portfolio/PortfolioPage';
import styles from './Trades.module.css';

export default function BookView() {
  return (
    <div className={styles.stack}>
      <StrategiesView />
      <PortfolioPage embedded />
    </div>
  );
}
