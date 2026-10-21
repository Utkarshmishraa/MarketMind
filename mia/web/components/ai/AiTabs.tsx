import Link from 'next/link';
import styles from './AiBoard.module.css';

// T-1217 / T-1223: the two AI pages (board and News & knowledge) inside the app, under the one "AI" top tab.
const TABS = [
  {href: '/ai', label: 'Systems & AI'},
  {href: '/ai/news', label: 'News & knowledge'},
] as const;

export default function AiTabs({current}: {current: '/ai' | '/ai/news'}) {
  return (
    <nav className={styles.tabs} aria-label="AI pages">
      {TABS.map((t) => (
        <Link key={t.href} href={t.href} className={styles.tab} aria-current={t.href === current ? 'page' : undefined}>{t.label}</Link>
      ))}
    </nav>
  );
}
