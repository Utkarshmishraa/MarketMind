'use client';
// Restored 9 Nov 2026 (owner: "refactor, not change"): the selected idea's AI note (the old Desk's AiNote card), from
// GET /api/ideas/desk/ai/explain (core/ideas/desk_ai_explain.py: one background generation per idea, "pending" at once
// while it writes, asked again after the served retry_after_s). Every answer carries the app's one AI label with its
// provider; the face shows its first sentence, the drawer the whole note. The AI never approves, sizes or executes a
// trade; a withheld or unavailable answer says why in the server's words.
import {useQuery} from '@tanstack/react-query';
import AiLabel from '@/components/ui/AiLabel';
import {getJson} from '@/lib/get-json';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {markdownBlocks} from '@/lib/ui-core/fact-format.js';
import {AI_PATH} from './case-model';
import styles from './Case.module.css';

/** The first sentence of an AI answer (the card face; the old desk-ai.js briefText). */
export function briefText(text) {
  const plain = String(text || '').replace(/\*\*/g, '').replace(/^\s*(Why it fired:)\s*/i, '').trim();
  const m = /^(.+?[.!?])(\s|$)/.exec(plain);
  return (m ? m[1] : plain).slice(0, 240);
}

/** The note's state from one answer: 'ready' | 'pending' | 'off' | 'unavailable' | 'withheld'. */
export function noteState(body) {
  if (!body) return 'pending';
  if (body.available) return 'ready';
  if (body.pending) return 'pending';
  if (body.withheld) return 'withheld';
  return body.ai_off ? 'off' : 'unavailable';
}

const WITHHELD_WHAT = {'a trade instruction': 'a trade instruction', 'personal advice': 'personal advice',
  'a price prediction': 'a price prediction'};

/**
 * T-3327 (owner 12 Nov 2026: 'Answer withheld: the model's answer contained a trade instruction ("buy")' on a Buy CE
 * idea, with a chat hint "Try asking ..." that has no place on an idea): the withheld note in plain words. The served
 * reason (ai safety.withheld_reason) names what the output rules stopped; this says it as a fact about the note, says
 * the idea itself is unchanged, and drops the chat hint. An unrecognised reason is kept as served after the plain line.
 */
export function withheldText(reason) {
  const served = String(reason || '').trim();
  const m = /contained (a trade instruction|personal advice|a price prediction)(?: \("([^"]+)"\))?/.exec(served);
  const what = m ? WITHHELD_WHAT[m[1]] : null;
  const word = m && m[2] ? ` (the word "${m[2]}")` : '';
  const head = 'The AI note for this idea is not shown';
  if (what) {
    return `${head}: its wording read like ${what}${word}, and the AI may only describe what the data shows, never tell `
      + 'you to trade. The idea itself is unchanged; this is about the note’s wording only.';
  }
  return served ? `${head}: ${served.replace(/^Answer withheld:\s*/i, '')}` : `${head}: the AI’s wording did not pass its rules.`;
}

function AiText({text}) {
  return markdownBlocks(text).map((b, i) => {
    const parts = ps => ps.map((x, j) => (x.bold ? <strong key={j}>{x.text}</strong> : <span key={j}>{x.text}</span>));
    if (b.type === 'ul' || b.type === 'ol') { const L = b.type; return <L key={i}>{b.items.map((it, j) => <li key={j}>{parts(it)}</li>)}</L>; }
    return <p key={i} className={styles.notice}>{parts(b.parts)}</p>;
  });
}

export function AiNoteView({body, error = '', brief = false}) {
  const state = error ? 'unavailable' : noteState(body);
  return <div data-testid="ai-note" data-state={state}>
    {state === 'pending' ? <p className={styles.state}>The AI is writing this explanation; it appears here when ready.</p>
      : state === 'off' ? <p className={styles.note} data-testid="ai-off">{body.reason}</p>
        : state === 'unavailable' ? <p className={styles.note}>AI assistant unavailable: {error || body?.reason || 'no answer'}</p>
          : state === 'withheld' ? <p className={styles.note} data-testid="ai-withheld">{withheldText(body.reason)}</p>
            : <div className={styles.ai}><AiLabel provider={String(body.provider || 'local AI')} /> {brief
              ? <p className={styles.notice} data-testid="ai-brief">{briefText(body.text)}</p> : <AiText text={body.text} />}
              {!brief && body.data_quality ? <p className={styles.state}>data quality (computed): {body.data_quality}</p> : null}</div>}
  </div>;
}

export default function AiNote({ideaId, brief = false}) {
  const q = useQuery({queryKey: ['desk-ai-note', ideaId], enabled: Boolean(ideaId), retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${ideasBaseUrl()}${AI_PATH(ideaId)}`, {maxAgeMs: 0}),
    refetchInterval: query => (query.state.data?.pending ? Math.max(2, Number(query.state.data.retry_after_s) || 5) * 1000 : false)});
  return <AiNoteView body={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} brief={brief} />;
}
