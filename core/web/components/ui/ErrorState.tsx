import type {ReactNode} from 'react';
import styles from './ui.module.css';

// T-1212: a failed read says so in words (never an empty or green panel). The message comes from the hook's error.
export interface ErrorStateProps {
  title?: ReactNode;
  message?: ReactNode;
  /** Optional retry control (the page wires it to the hook's refetch). */
  action?: ReactNode;
}

export default function ErrorState({title = 'Could not load', message, action}: ErrorStateProps) {
  return (
    <div className={styles.errorState} role="alert" data-ui="error-state">
      <svg width="12" height="12" viewBox="0 0 10 10" aria-hidden="true" focusable="false"><rect x="1" y="1" width="8" height="8" rx="1" fill="currentColor" /></svg>
      <div>
        <strong>{title}</strong>
        {message ? <p className={styles.stateText}>{message}</p> : null}
        {action ? <div className={styles.stateAction}>{action}</div> : null}
      </div>
    </div>
  );
}
