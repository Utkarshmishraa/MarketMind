// T-1474 (owner 23 Oct 2026: on every page what needs action comes first, then what is useful now, then reference): the
// ONE urgency scale of the web app. Every card, row or bar that ranks by urgency says data-urgency="act|watch|info"; the
// colours are the global [data-urgency] tokens (app/globals.css: act = crit, watch = act, info = neutral) and the words
// are URGENCY_WORDS, the same on every page. Quiet is the default: nothing urgent reads info, never red.
// Section order per market phase is core/config/ui/order.json (pageOrder); a section holding an act item moves ahead.
import ORDER from '../../config/ui/order.json';
import {URGENCY} from './ui-core/urgency-words.js';   // the levels and words (URGENCY_WORDS) live in the shared core
export type Urgency = 'act' | 'watch' | 'info';
const LEVELS: readonly string[] = URGENCY;
const isUrgency = (value: unknown): boolean => LEVELS.includes(String(value || '').toLowerCase());
const urgencyLevel = (value: unknown): string => (value === true ? 'act' : isUrgency(value) ? String(value).toLowerCase() : urgencyOf(value));

// the tiers the pages already set (Trades chips, Desk rows, Alert box items) on the one scale
const FROM_TIER: Readonly<Record<string, Urgency>> = Object.freeze({critical: 'act', crit: 'act', action: 'watch', act: 'watch', decide: 'watch', watch: 'watch'});

/** 'act' | 'watch' | 'info' for an existing tier word; anything else (info, ok, unknown) is info. */
export const urgencyOf = (tier: unknown): Urgency => FROM_TIER[String(tier || '').toLowerCase()] || 'info';

/** The items ordered act, watch, info; within a level the incoming order stays (a stable sort). */
export function byUrgency<T>(items: readonly T[] | null | undefined, levelOf: (x: T) => string): T[] {
  const rank = (x: T): number => LEVELS.indexOf(levelOf(x));
  return [...(items || [])].map((x, i): [T, number] => [x, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([x]) => x);
}

/** A page's section ids in the order of this phase (order.json); an unknown phase reads 'session' (fresh, never a
 *  guessed closed market). */
export function pageOrder(page: string, phase: string): string[] {
  const p: Record<string, string[] | undefined> = (ORDER as unknown as Record<string, Record<string, string[]>>)[page] || {};
  return [...(p[phase] || p.session || [])];
}

// T-2196 (owner 29 Oct 09:35: "My trades comes at the bottom — it should be on top of the list on all pages, specially
// on the Charts page"): the trader's own open trades lead every page's list, in every phase and ahead of any other
// section's urgency (Closed today after the close on Trades). The one rule: per page, the section ids that hold the
// trader's own open trades. T-2507 B2: the Desk has none (your trades are on Trades).
export const OWN_TRADES_FIRST: Readonly<Record<string, readonly string[]>> = Object.freeze({
  trades: Object.freeze(['open']),            // Trades: Open (carried legs are a chip on the card, owner 5 Nov)
  chart: Object.freeze(['my-trades']),        // the Charts menu's My trades (components/chart/rail-model.js)
});

/** The items (section ids, or sections with `idOf`) with the page's own-trades sections first; otherwise the incoming
 *  order stays (a stable split). */
export function ownTradesFirst<T>(page: string, items: readonly T[] | null | undefined, idOf: (x: T) => unknown = x => (x && typeof x === 'object' ? (x as {id?: unknown}).id : x)): T[] {
  const own: readonly unknown[] = OWN_TRADES_FIRST[page] || [];
  const list = [...(items || [])];
  return [...list.filter(x => own.includes(idOf(x))), ...list.filter(x => !own.includes(idOf(x)))];
}

/** The sections ordered for the phase: the trader's own open trades first (T-2196), then ids holding an act item, then
 *  the phase order. */
export function orderSections(page: string, phase: string, levelOfSection: (id: string) => unknown, configuredOrder: string[] = pageOrder(page, phase)): string[] {
  return ownTradesFirst(page, byUrgency(configuredOrder, id => urgencyLevel(levelOfSection(id))));
}

/** The page's sections (objects with an `id`) ordered by orderSections; a section the config does not name keeps its
 *  incoming place after the named ones of its own urgency (never a lost section, and never a watch section below the
 *  info ones: T-2862, live 5 Nov: Tomorrow's watchlist under the Dashboard's info cards). `levelOfSection(section)`. */
export function orderedSections<S extends {id: string}>(page: string, phase: string, sections: readonly S[] | null | undefined,
  levelOfSection: (section: S | Record<string, never>) => unknown, configuredOrder: string[] = pageOrder(page, phase)): S[] {
  const byId = new Map((sections || []).map(s => [s.id, s]));
  const order = orderSections(page, phase, id => levelOfSection(byId.get(id) || {}), configuredOrder).filter(id => byId.has(id));
  const all: S[] = [...order.map(id => byId.get(id) as S), ...(sections || []).filter(s => !order.includes(s.id))];
  return ownTradesFirst(page, byUrgency(all, s => urgencyLevel(levelOfSection(s))));
}

/** The level of a group: its most urgent member's (info when empty). */
export const topUrgency = (levels: readonly unknown[] | null | undefined): string => LEVELS.find(l => (levels || []).includes(l)) || 'info';
