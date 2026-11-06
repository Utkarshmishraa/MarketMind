import styles from './ui.module.css';

// T-1212: one status chip for every page. The server (or the page's hook) decides the state; this only shows it. Every
// state carries a WORD and a SHAPE, so colour never carries the meaning alone (tokens.json v1.2 rule).
export type ChipState =
  | 'LIVE' | 'STALE' | 'DELAYED' | 'REPLAY' | 'SHADOW' | 'RESEARCH'
  | 'APPROVED' | 'ACTIVE' | 'UNAVAILABLE' | 'OFF' | 'INSUFFICIENT' | 'UNCALIBRATED'
  // T-1217: service health from the operations board (mm.operations_board.v1), decided by the server.
  | 'OK' | 'WARN' | 'FAULT' | 'DEGRADING';

type Shape = 'dot' | 'triangle' | 'half' | 'hatched' | 'diamond' | 'ring' | 'check' | 'dash' | 'square' | 'dashedRing' | 'outline';
type Tone = 'ok' | 'action' | 'info' | 'decide' | 'muted' | 'critical';

/** Presentation only: the word, tone and shape for each state. No state is ever derived here. */
export const CHIP_STATES: Record<ChipState, {word: string; tone: Tone; shape: Shape}> = {
  LIVE: {word: 'LIVE', tone: 'ok', shape: 'dot'},
  STALE: {word: 'STALE', tone: 'action', shape: 'triangle'},
  DELAYED: {word: 'DELAYED', tone: 'action', shape: 'half'},
  REPLAY: {word: 'REPLAY', tone: 'info', shape: 'hatched'},
  SHADOW: {word: 'WATCHED ONLY', tone: 'decide', shape: 'diamond'},
  RESEARCH: {word: 'RESEARCH', tone: 'info', shape: 'ring'},
  APPROVED: {word: 'APPROVED', tone: 'ok', shape: 'check'},
  ACTIVE: {word: 'ACTIVE', tone: 'ok', shape: 'square'},
  UNAVAILABLE: {word: 'Not available', tone: 'muted', shape: 'dash'},
  OFF: {word: 'OFF', tone: 'muted', shape: 'ring'},
  INSUFFICIENT: {word: 'INSUFFICIENT', tone: 'muted', shape: 'dashedRing'},
  UNCALIBRATED: {word: 'NOT YET TESTED', tone: 'action', shape: 'outline'},   // runs, but its settings are not tested on past data (spec 12; T-1473 word)
  OK: {word: 'OK', tone: 'ok', shape: 'dot'},
  WARN: {word: 'WARN', tone: 'action', shape: 'triangle'},
  FAULT: {word: 'FAULT', tone: 'critical', shape: 'square'},
  DEGRADING: {word: 'DEGRADING', tone: 'action', shape: 'half'},
};

function ShapeIcon({shape}: {shape: Shape}) {
  const common = {width: 10, height: 10, viewBox: '0 0 10 10', 'aria-hidden': true, focusable: false, className: styles.chipShape} as const;
  switch (shape) {
    case 'outline': return <svg {...common} data-shape="outline"><rect x="1.5" y="1.5" width="7" height="7" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>;
    case 'dot': return <svg {...common} data-shape="dot"><circle cx="5" cy="5" r="4" fill="currentColor" /></svg>;
    case 'triangle': return <svg {...common} data-shape="triangle"><path d="M5 1 9.5 9h-9z" fill="currentColor" /></svg>;
    case 'half': return <svg {...common} data-shape="half"><circle cx="5" cy="5" r="3.8" fill="none" stroke="currentColor" strokeWidth="1.4" /><path d="M5 1.2a3.8 3.8 0 0 1 0 7.6z" fill="currentColor" /></svg>;
    case 'hatched': return <svg {...common} data-shape="hatched"><rect x="0.7" y="0.7" width="8.6" height="8.6" fill="none" stroke="currentColor" strokeWidth="1.2" /><path d="M1 6 6 1M4 9 9 4" stroke="currentColor" strokeWidth="1.2" /></svg>;
    case 'diamond': return <svg {...common} data-shape="diamond"><path d="M5 0.8 9.2 5 5 9.2 0.8 5z" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>;
    case 'ring': return <svg {...common} data-shape="ring"><circle cx="5" cy="5" r="3.8" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>;
    case 'check': return <svg {...common} data-shape="check"><path d="M1.2 5.3 4 8l4.8-6" fill="none" stroke="currentColor" strokeWidth="1.8" /></svg>;
    case 'square': return <svg {...common} data-shape="square"><rect x="1" y="1" width="8" height="8" rx="1" fill="currentColor" /></svg>;
    case 'dash': return <svg {...common} data-shape="dash"><path d="M1 5h8" stroke="currentColor" strokeWidth="2" /></svg>;
    case 'dashedRing': return <svg {...common} data-shape="dashedRing"><circle cx="5" cy="5" r="3.8" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2 1.6" /></svg>;
  }
}

export interface StatusChipProps {
  /** Given by the server or the hook; never computed by the page from colours or ages. */
  state: ChipState;
  /** Replaces the standard word, e.g. "Kite connected". The state's word stays in the accessible name. */
  label?: string;
  /** Short age or reason after the word, e.g. "checked 40 s ago". */
  detail?: string;
  title?: string;
}

export default function StatusChip({state, label, detail, title}: StatusChipProps) {
  const spec = CHIP_STATES[state] || CHIP_STATES.UNAVAILABLE;
  const known = Boolean(CHIP_STATES[state]);
  const word = label || spec.word;
  const name = [label && label !== spec.word ? `${spec.word}: ${label}` : spec.word, detail].filter(Boolean).join(', ');
  return (
    <span className={styles.chip} data-state={known ? state : 'UNAVAILABLE'} data-tone={spec.tone} title={title} aria-label={name} role="status">
      <ShapeIcon shape={spec.shape} />
      <span className={styles.chipWord}>{word}</span>
      {detail ? <span className={styles.chipDetail}>{detail}</span> : null}
    </span>
  );
}
