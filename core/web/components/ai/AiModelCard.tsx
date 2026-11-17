'use client';
// T-1221 (owner 22 Oct): "a Start AI button. default should be on in market hours and need basis when required".
// The watchdog loads the model on trading days 08:55-15:45 IST; outside that window (or after an unload) this button
// loads it on need, and it unloads by itself later (bounded keep-alive). The state word and the check time come from
// AIAD (hooks/useAiModel.ts); this card only shows them. Loading a model never approves, sizes or places a trade.
import {StatusChip} from '@/components/ui';
import type {ChipState} from '@/components/ui';
import type {AiModelState} from '@/hooks/useAiModel';
import {istClockLabel} from '@/lib/ist-format';
import GlanceRows from '@/components/ui/GlanceRows';
import styles from './AiBoard.module.css';

const CHIP: Record<string, {state: ChipState; label: string}> = {
  loaded: {state: 'LIVE', label: 'Loaded'},
  idle: {state: 'OFF', label: 'Idle'},
  loading: {state: 'DELAYED', label: 'Loading'},
  unavailable: {state: 'UNAVAILABLE', label: 'No answer'},   // T-2868: what happened, not a code word
  checking: {state: 'DELAYED', label: 'Checking'},   // T-1403: the first read has not answered yet
};

export function modelChip(word: unknown): {state: ChipState; label: string} {
  return CHIP[String(word)] || CHIP.unavailable;   // an unknown word is never shown as loaded
}

/** T-2868 (live 5 Nov: 'Model —'): why no model is named, in words. */
export function modelReason(word: string): string {
  return word === 'idle' ? 'none loaded' : word === 'loading' ? 'loading' : word === 'checking' ? 'checking'
    : word === 'loaded' ? 'loaded, name not sent' : 'not known: no answer';   // the chip's sentence says why
}

/** T-3814: the button's words per state (pressable only when idle) and the Now row's short answer. */
export const BUTTON_WORD: Record<string, string> = {idle: 'Start AI', loading: 'Starting AI...', loaded: 'Loaded: nothing to start',
  checking: 'Checking…', unavailable: 'Start AI (state not known)'};
export const NOW_WORD: Record<string, string> = {loaded: 'answers now', idle: 'loads on Start AI or the first question',
  loading: 'loading, up to a minute', checking: 'checking', unavailable: 'the status check did not answer'};

export interface AiModelViewProps {
  model: AiModelState | null;
  /** the first read has not answered yet */
  pending?: boolean;
  readError?: string;
  starting?: boolean;
  startError?: string;
  onStart?: () => void;
}

/** The model state, why, the details and Start AI, without a frame: the AI page draws it inside its "Local model" card. */
export function AiModelBody({model, pending = false, readError, starting = false, startError, onStart}: AiModelViewProps) {
  const word = starting ? 'loading' : readError ? 'unavailable' : pending && !model ? 'checking' : model?.state || 'unavailable';
  const chip = modelChip(word);
  const checked = istClockLabel(model?.checked_at);
  const canStart = word === 'idle' && !starting;
  const names = (model?.models || []).map((m) => m.name).filter(Boolean).join(', ');
  const why = word === 'loaded' ? 'The model is loaded.'
    : word === 'loading' ? 'Loading the model; this takes up to a minute.'
      : word === 'checking' ? 'Checking the model state.'
        : word === 'unavailable' ? 'The AI status check did not answer. It may be off or taking too long to respond.'
          : 'The model is not loaded. Start it now; it unloads by itself later.';
  return (
    <div data-testid="ai-start" data-state={word}>
      <StatusChip state={chip.state} label={chip.label} detail={checked ? `checked ${checked}` : 'not checked yet'} />
      {(model?.detail || readError || model?.last_start?.status === 'error') ? <details>
        <summary>Show details</summary>
        {model?.detail || readError ? <p>{readError || model?.detail}</p> : null}
        {model?.last_start?.status === 'error' ? <p>Last start failed: {model.last_start.detail}</p> : null}
      </details> : null}
      <div className={styles.command}>
        {/* T-3814 (live 17 Nov: "Start AI" beside "Loaded"): the button says why it cannot be pressed */}
        <button type="button" className={styles.copy} onClick={onStart} disabled={!canStart} aria-disabled={!canStart} title={why} data-testid="ai-start-button">
          {BUTTON_WORD[word] || 'Start AI'}
        </button>
        {startError ? <span className={styles.note} role="alert">{startError}</span> : null}
      </div>
      {/* T-2532: under the button (it never moves): the model, and why in one click (the state's sentence in the drawer) */}
      <GlanceRows scope="ai-model" label="Local model" testId="ai-start-why" rows={[
        {key: 'why', label: 'Now', value: NOW_WORD[word] || chip.label, sentence: why, title: 'Local model'},   // T-3814: not "Why: Loaded"
        // T-2868: no bare dash: which model, or why none is named
        {key: 'model', label: 'Model', value: names || modelReason(word)},
      ]} />
    </div>
  );
}
