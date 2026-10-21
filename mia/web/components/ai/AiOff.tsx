'use client';
// T-1219: the AI-off state (T-1172 profile: AI starts on demand). Says so plainly, shows UNAVAILABLE, and gives the
// one command that starts it, with a copy button. The Start AI button (T-1221, AiModelCard) loads the model only when
// the AI service runs; starting the container itself stays this command (no Docker socket in any container).
import {useState} from 'react';
import {Card, StatusChip} from '@/components/ui';
import {AI_OFF_TEXT, AI_ON_COMMAND} from './model';
import styles from './AiBoard.module.css';

export default function AiOff({message = AI_OFF_TEXT, reason}: {message?: string; reason?: string | null}) {
  const [copied, setCopied] = useState<'idle' | 'done' | 'failed'>('idle');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(AI_ON_COMMAND);
      setCopied('done');
    } catch {
      setCopied('failed');   // shown to the user: the command stays visible to type by hand
    }
  };
  return (
    <Card title="AI" id="ai-off" state={<StatusChip state="UNAVAILABLE" label="AI off" />}
      meta="System cards above keep working; only the AI figures wait for AI to start.">
      <p className={styles.note} data-testid="ai-off-message">{message}</p>
      {reason ? <p className={styles.note}>Reason: {reason}</p> : null}
      <div className={styles.command}>
        <span className={styles.note}>Start it on this PC with</span>
        <code data-testid="ai-on-command">{AI_ON_COMMAND}</code>
        <button type="button" className={styles.copy} onClick={copy} aria-label={`Copy the command ${AI_ON_COMMAND}`}>
          {copied === 'done' ? 'Copied' : 'Copy'}
        </button>
        {copied === 'failed' ? <span className={styles.note} role="status">Copy was blocked by the browser; type the command instead.</span> : null}
      </div>
    </Card>
  );
}
