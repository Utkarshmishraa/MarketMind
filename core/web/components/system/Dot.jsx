// T-2492: the one dot of a level on the System screens (Health, Jobs): colour AND shape (circle fine, triangle watch,
// square act now), never colour alone.
import styles from './SystemScreens.module.css';

const TONE = Object.freeze({act: 'crit', watch: 'act', info: 'ok', unknown: 'act'});

export default function Dot({level}) {
  return <span className={styles.dot} data-tone={TONE[level]} aria-hidden="true" />;
}
