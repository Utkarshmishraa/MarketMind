'use client';
import styles from './PersonalTrades.module.css';

export default function TradeTag({tier, children}) {
  return <span className={styles.tag} data-tier={tier}>{children}</span>;
}
