// T-1474 (owner 23 Oct 2026: on every page what needs action comes first, then what is useful now, then reference): the
// ONE urgency scale of the web app. Every card, row or bar that ranks by urgency says data-urgency="act|watch|info"; the
// colours are the global [data-urgency] tokens (app/globals.css: act = crit, watch = act, info = neutral) and the words
// are URGENCY_WORDS, the same on every page. Quiet is the default: nothing urgent reads info, never red.
// Section order per market phase is mia/config/ui/order.json (pageOrder); a section holding an act item moves ahead.
import ORDER from '../../config/ui/order.json';

export const URGENCY = Object.freeze(['act', 'watch', 'info']);
export const URGENCY_WORDS = Object.freeze({act: 'Act now', watch: 'Watch', info: ''});
const isUrgency = value => URGENCY.includes(String(value || '').toLowerCase());
const urgencyLevel = value => (value === true ? 'act' : isUrgency(value) ? String(value).toLowerCase() : urgencyOf(value));

// the tiers the pages already set (Trades chips, Desk rows, Alert box items) on the one scale
const FROM_TIER = Object.freeze({critical: 'act', crit: 'act', action: 'watch', act: 'watch', decide: 'watch', watch: 'watch'});

/** 'act' | 'watch' | 'info' for an existing tier word; anything else (info, ok, unknown) is info. */
export const urgencyOf = tier => FROM_TIER[String(tier || '').toLowerCase()] || 'info';

/** The items ordered act, watch, info; within a level the incoming order stays (a stable sort). */
export function byUrgency(items, levelOf) {
  const rank = x => URGENCY.indexOf(levelOf(x));
  return [...(items || [])].map((x, i) => [x, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([x]) => x);
}

/** A page's section ids in the order of this phase (order.json); an unknown phase reads 'session' (fresh, never a
 *  guessed closed market). */
export function pageOrder(page, phase) {
  const p = ORDER[page] || {};
  return [...(p[phase] || p.session || [])];
}

/** The sections ordered for the phase: ids holding an act item first, then the phase order. */
export function orderSections(page, phase, levelOfSection, configuredOrder = pageOrder(page, phase)) {
  return byUrgency(configuredOrder, id => urgencyLevel(levelOfSection(id)));
}

/** The page's sections (objects with an `id`) ordered by orderSections; a section the config does not name keeps its
 *  place after them (never a lost section). `isAct(section)` says whether it holds an act item. */
export function orderedSections(page, phase, sections, levelOfSection, configuredOrder = pageOrder(page, phase)) {
  const byId = new Map((sections || []).map(s => [s.id, s]));
  const order = orderSections(page, phase, id => levelOfSection(byId.get(id) || {}), configuredOrder).filter(id => byId.has(id));
  return [...order.map(id => byId.get(id)), ...(sections || []).filter(s => !order.includes(s.id))];
}

/** The level of a group: its most urgent member's (info when empty). */
export const topUrgency = levels => URGENCY.find(l => (levels || []).includes(l)) || 'info';
