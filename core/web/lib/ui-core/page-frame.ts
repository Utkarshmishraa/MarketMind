// Owner 16 Nov 2026 ("No two UI pages should look completely different; layout and components must be reused so repeat
// fix work is avoided"): the ONE page frame's rules, pure (components/ui/PageLayout draws them):
//   rankCards   the act-now / watch / info order of every page's cards (a card with nothing to act on, `calm`, or
//               nothing to show, `empty`, ranks info; `lead` cards, the trader's own open trades, stay first)
//   frameState  the one page state line: loading / error / closed / empty, in words (never a blank page or a spinner)
import {URGENCY} from './urgency-words';
import {offMarketMode} from './session-mode';

export type FrameCard = {calm?: unknown; empty?: unknown; urgency?: unknown; lead?: unknown};
const LEVELS: readonly string[] = URGENCY;
const levelOf = (c: FrameCard | null | undefined): string => (c && (c.calm || c.empty) ? 'info' : LEVELS.includes(c?.urgency as string) ? (c?.urgency as string) : 'info');

/** The cards in the one order: lead cards first, then act now, watch, info; the page's order within a level. */
export function rankCards<C extends FrameCard | null | undefined>(cards: readonly C[] | null | undefined): C[] {
  const rank = (c: C): number => (c?.lead ? -1 : LEVELS.indexOf(levelOf(c)));
  return [...(cards || [])].map((c, i): [C, number] => [c, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([c]) => c);
}

export const FRAME_WORDS = Object.freeze({
  loading: 'Reading this page…',
  error: 'This page could not be read',
  closed: 'Market closed · the last session’s figures',
  empty: 'Nothing to show yet',
});

/**
 * The page's one state line, or null when the page shows its data. `state` = 'loading' | 'error' | 'empty' | null;
 * `reason` = why (error, empty); `session` = the shell's session answer (closed adds the closed line, never a stale one).
 * -> {kind, text, tone}
 */
export function frameState({state = null, reason = '', session = null}: {state?: string | null; reason?: string; session?: unknown} = {}): {kind: string; text: string; tone: string} | null {
  if (state === 'loading') return {kind: 'loading', text: FRAME_WORDS.loading, tone: 'info'};
  if (state === 'error') return {kind: 'error', text: `${FRAME_WORDS.error}${reason ? `: ${reason}` : ''}`, tone: 'crit'};
  if (state === 'empty') return {kind: 'empty', text: `${FRAME_WORDS.empty}${reason ? `: ${reason}` : ''}`, tone: 'info'};
  // closed only when the page asks (its figures are the last session's); the header already says the market is closed
  if (state === 'closed' && (session === null || offMarketMode(session))) return {kind: 'closed', text: FRAME_WORDS.closed, tone: 'info'};
  return null;
}
