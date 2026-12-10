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
import {markdownBlocks} from '@/lib/ui-core/fact-format';
import {useShellAccess} from '@/lib/use-shell-status';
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

/** The expanded note without the sentence the card's face already shows (it was printed twice). */
export function restText(text) {
  return String(text || '').replace(briefText(text), '').replace(/(\*\*)?Why it fired:(\*\*)?\s*(?=(\*\*)?What to check|$)/i, '').trim();
}

function AiText({text}) {
  return markdownBlocks(text).map((b, i) => {
    const parts = ps => ps.map((x, j) => (x.bold ? <strong key={j}>{x.text}</strong> : <span key={j}>{x.text}</span>));
    if (b.type === 'ul' || b.type === 'ol') { const L = b.type; return <L key={i}>{b.items.map((it, j) => <li key={j}>{parts(it)}</li>)}</L>; }
    return <p key={i} className={styles.notice}>{parts(b.parts)}</p>;
  });
}

const VERDICT_WORDS = {WORKS: 'more likely than not to reach the first target before the stop',
  FAILS: 'less likely than not to reach the first target before the stop'};

/**
 * T-3656 (owner 16 Nov 2026): the Round 3 explainer block (core ideas/alerts/second_opinion.explainer_block). The verdict
 * is drawn from the numeric score only (`block.verdict`, built by the server from the second-opinion model's number); the
 * AI part adds cited reasons, the unknown facts, its model, prompt version, time, latency and validation status, or
 * "explanation unavailable". Nothing from the AI's own answer can change the verdict shown. null when there is no block.
 */
export function explainerView(block) {
  if (!block || typeof block !== 'object') return null;
  const v = block.verdict && typeof block.verdict === 'object' ? block.verdict : null;
  const ai = block.ai && typeof block.ai === 'object' ? block.ai : {};
  const ok = ai.status === 'ok' && Array.isArray(ai.why);
  const p = v && Number.isFinite(Number(v.probability)) ? Math.round(Number(v.probability) * 100) : null;
  const verdict = v && VERDICT_WORDS[v.read]
    ? `Numbers: ${VERDICT_WORDS[v.read]}${p === null ? '' : ` (${p} % chance)`}` : 'Numbers: no verdict yet';
  const meta = [ai.model, ai.prompt_version ? `prompt ${ai.prompt_version}` : null, ai.at,
    Number.isFinite(Number(ai.latency_ms)) && ai.latency_ms !== null ? `${Math.round(Number(ai.latency_ms))} ms` : null,
    `check ${ai.validation || 'not checked'}`].filter(Boolean).join(' · ');
  return {verdict, ok,
    lines: ok ? ai.why.map((w) => ({text: String(w?.text || ''), cites: Array.isArray(w?.cites) ? w.cites.map(String) : []})) : [],
    unknown: ok && Array.isArray(ai.unknown) ? ai.unknown.map(String) : [],
    words: ok ? null : String(ai.words || 'explanation unavailable'), meta,
    label: 'AI explainer, EXPERIMENTAL (owner only until its 50-case review)'};
}

function ExplainerBlock({block}) {
  const x = explainerView(block);
  if (!x) return null;
  return <div data-testid="ai-explainer" data-ok={x.ok ? '1' : '0'}>
    <p className={styles.notice} data-testid="explainer-verdict"><strong>{x.verdict}</strong></p>
    <p className={styles.state}>{x.label}</p>
    {x.ok ? <ul>{x.lines.map((l, i) => <li key={i}>{l.text} <span className={styles.state}>({l.cites.join(', ')})</span></li>)}</ul>
      : <p className={styles.note} data-testid="explainer-unavailable">{x.words}</p>}
    {x.unknown.length ? <p className={styles.state}>Not known at the alert: {x.unknown.join(', ')}</p> : null}
    <p className={styles.state} data-testid="explainer-meta">{x.meta}</p>
  </div>;
}

// Owner 16 Nov 2026: a tester reads Ideas but starts no work on the local AI, and the note is written on read, so the
// front door refuses a tester this read (middleware.js). The card says so in plain words: no error, no retry.
export const OWNER_SCREEN_LINE = 'AI note: on the owner’s screen only';

/** True when the note is not for this screen: a tester's, or any screen the front door refused the read (403). */
export const ownerScreenOnly = (access, error) => access === 'tester' || Number(error?.status) === 403;

/** `under` (T-3920, live 17 Nov 2026: "more" drew the 'AI · qwen3:8b · not advice' line twice): this note is the card's
 *  expanded part, drawn under the card's own face (the brief note), which already carries the AI label and, while there
 *  is no note, the one line saying why. So here the label and that line are not drawn again: the whole note only. */
export function AiNoteView({body, error = '', brief = false, ownerScreen = false, under = false}) {
  if (ownerScreen) return under ? null : <div data-testid="ai-note" data-state="owner-screen"><p className={styles.state} data-testid="ai-owner-screen">{OWNER_SCREEN_LINE}</p></div>;
  const state = error ? 'unavailable' : noteState(body);
  if (under && state !== 'ready') return body?.explainer ? <div data-testid="ai-note-more" data-state={state}><ExplainerBlock block={body.explainer} /></div> : null;
  return <div data-testid={under ? 'ai-note-more' : 'ai-note'} data-state={state}>
    {!brief && body?.explainer ? <ExplainerBlock block={body.explainer} /> : null}
    {state === 'pending' ? <p className={styles.state}>The AI is writing this explanation; it appears here when ready.</p>
      : state === 'off' ? <p className={styles.note} data-testid="ai-off">{body.reason}</p>
        : state === 'unavailable' ? <p className={styles.note}>AI assistant unavailable: {error || body?.reason || 'no answer'}</p>
          : state === 'withheld' ? <p className={styles.note} data-testid="ai-withheld">{withheldText(body.reason)}</p>
            : <div className={styles.ai}>{under ? null : <AiLabel provider={String(body.provider || 'local AI')} />} {brief
              ? <p className={styles.notice} data-testid="ai-brief">{briefText(body.text)}</p> : <AiText text={under ? restText(body.text) : body.text} />}
              {!brief && body.data_quality ? <p className={styles.state}>data quality (computed): {body.data_quality}</p> : null}</div>}
  </div>;
}

export default function AiNote({ideaId, brief = false, under = false}) {
  const access = useShellAccess();   // not asked on a tester's screen
  const q = useQuery({queryKey: ['desk-ai-note', ideaId], enabled: Boolean(ideaId) && access !== 'tester', retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${ideasBaseUrl()}${AI_PATH(ideaId)}`, {maxAgeMs: 0}),
    refetchInterval: query => (query.state.data?.pending ? Math.max(2, Number(query.state.data.retry_after_s) || 5) * 1000 : false)});
  return <AiNoteView body={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} brief={brief} under={under}
    ownerScreen={ownerScreenOnly(access, q.error)} />;
}
