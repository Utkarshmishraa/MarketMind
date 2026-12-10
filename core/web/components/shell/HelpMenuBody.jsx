// T-2524: the header ? menu's items, loaded when the menu first opens (Strip.jsx HelpMenu keeps the button, the state
// and the popover behaviour). The version line goes through the one plain-words map (T-1473), which is no longer in the
// shell every page loads first.
import {openAsk} from '@/lib/ask-open';
import {plainText} from '@/lib/plain-words';
import {NO_ORDERS_LINE} from './model';
import styles from './Shell.module.css';

export default function HelpMenuBody({learn, onLearn, density, onDensity, pick, onAbout, onHelp, onTour, version}) {
  return (
    <>
      <button type="button" className="ui-plain" role="menuitem" data-control="ask" onClick={pick(() => openAsk())}>Ask MarketMind</button>
      <button type="button" className="ui-plain" role="menuitem" data-control="about" onClick={pick(onAbout)}>About this page</button>
      <button type="button" className="ui-plain" role="menuitem" data-control="help" onClick={pick(onHelp)}>Help: keyboard shortcuts</button>
      <button type="button" className="ui-plain" role="menuitem" data-control="tour" onClick={pick(onTour)}>Tour of the screen</button>
      <button type="button" className="ui-plain" role="menuitemcheckbox" aria-checked={learn} data-control="learn" onClick={onLearn}
        title="Learn mode: plain-words notes on what the Market panel says">Learn mode {learn ? 'ON' : 'OFF'}</button>
      <div className={styles.menuRow} role="group" aria-label="Display density" data-control="density">
        <span>Density</span>
        <button type="button" className="ui-plain" aria-pressed={density === 'comfort'} onClick={() => onDensity('comfort')} title="Comfort: larger rows">Comfort</button>
        <button type="button" className="ui-plain" aria-pressed={density === 'compact'} onClick={() => onDensity('compact')} title="Compact: denser rows">Compact</button>
      </div>
      {/* T-2507 (design 8.1): the one fixed fact, not a status (it left the strip) */}
      <span className={styles.menuNote} role="none" data-testid="no-orders-line">{NO_ORDERS_LINE}</span>
      <span className={styles.menuVersion} role="none" data-testid="marketmind-version" aria-label={`Version ${version}`} title={`Version ${version}`}>Version {plainText(version)}</span>
    </>
  );
}
