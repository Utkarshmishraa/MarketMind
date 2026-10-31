// T-2524: the "Tour of the screen" steps (the ? menu), loaded when the tour opens (Shell.jsx) instead of with the shell.
import {TOUR} from './teaching';
import styles from './Shell.module.css';

export default function ShellTour() {
  return <ol className={styles.tour}>{TOUR.map(([h, text]) => <li key={h}><b>{h}.</b> {text}</li>)}</ol>;
}
