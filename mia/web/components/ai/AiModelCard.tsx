'use client';
// T-1221 (owner 22 Oct): "a Start AI button. default should be on in market hours and need basis when required".
// The watchdog loads the model on trading days 08:55-15:45 IST; outside that window (or after an unload) this button
// loads it on need, and it unloads by itself later (bounded keep-alive). The state word and the check time come from
// AIAD (hooks/useAiModel.ts); this card only shows them. Loading a model never approves, sizes or places a trade.
import {Card, StatusChip} from '@/components/ui';
import type {ChipState} from '@/components/ui';
import {type AiModelState, useAiModel, useStartAi} from '@/hooks/useAiModel';
import {fmtIst} from './model';
import styles from './AiBoard.module.css';

const CHIP: Record<string, {state: ChipState; label: string}> = {
  loaded: {state: 'LIVE', label: 'Loaded'},
  idle: {state: 'OFF', label: 'Idle'},
  loading: {state: 'DELAYED', label: 'Loading'},
  unavailable: {state: 'UNAVAILABLE', label: 'Unavailable'},
};

export function modelChip(word: unknown): {state: ChipState; label: string} {
  return CHIP[String(word)] || CHIP.unavailable;   // an unknown word is never shown as loaded
}

export interface AiModelViewProps {
  model: AiModelState | null;
  readError?: string;
  starting?: boolean;
  startError?: string;
  onStart?: () => void;
}

export function AiModelView({model, readError, starting = false, startError, onStart}: AiModelViewProps) {
  const word = starting ? 'loading' : readError ? 'unavailable' : model?.state || 'unavailable';
  const chip = modelChip(word);
  const checked = fmtIst(model?.checked_at);
  const canStart = word === 'idle' && !starting;
  const names = (model?.models || []).map((m) => m.name).filter(Boolean).join(', ');
  const why = word === 'loaded' ? 'The model is loaded.'
    : word === 'loading' ? 'Loading the model; this takes up to a minute.'
      : word === 'unavailable' ? 'The AI status check did not answer. It may be off or taking too long to respond.'
        : 'The model is not loaded. Start it now; it unloads by itself later.';
  return (
    <Card title="Local model" id="ai-start"
      state={<StatusChip state={chip.state} label={chip.label} detail={checked ? `checked ${checked}` : 'not checked yet'} />}
      meta="On by itself on trading days 08:55-15:45 IST; outside those hours start it here when you need it.">
      <p className={styles.note} data-testid="ai-start-why">{why}</p>
      {names ? <p className={styles.note}>Model: {names}</p> : null}
      {(model?.detail || readError || model?.last_start?.status === 'error') ? <details>
        <summary>Show details</summary>
        {model?.detail || readError ? <p>{readError || model?.detail}</p> : null}
        {model?.last_start?.status === 'error' ? <p>Last start failed: {model.last_start.detail}</p> : null}
      </details> : null}
      <div className={styles.command}>
        <button type="button" className={styles.copy} onClick={onStart} disabled={!canStart} aria-disabled={!canStart}>
          {word === 'loading' ? 'Starting AI...' : 'Start AI'}
        </button>
        {startError ? <span className={styles.note} role="alert">{startError}</span> : null}
      </div>
    </Card>
  );
}

export default function AiModelCard() {
  const query = useAiModel();
  const start = useStartAi();
  return (
    <AiModelView model={query.data ?? null} readError={query.error instanceof Error ? query.error.message : undefined}
      starting={start.isPending} startError={start.error instanceof Error ? start.error.message : undefined}
      onStart={() => start.mutate()} />
  );
}
