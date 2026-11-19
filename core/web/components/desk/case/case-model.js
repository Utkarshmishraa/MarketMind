// Owner 9 Nov 2026 ("refactor, not change"): the selected Desk idea's case, served again by the ideas service as ONE
// prepared read (GET /api/ideas/desk/idea/{event_id}, core/ideas/idea_detail.py). This file only names the read, orders
// the served cards with the page's own ones (the old Desk's CARD_ORDER: act now, watch, information) and holds the old
// Desk's key map (desk-view.js KEY_HELP / deskKeyOf, moved back). Pure: no DOM, fetch or clock of its own.

export const IDEA_PATH = id => `/api/ideas/desk/idea/${encodeURIComponent(id)}`;
export const IDEA_KEY = id => ['desk-idea', String(id)];
export const AI_PATH = ideaId => `/api/ideas/desk/ai/explain?idea_id=${encodeURIComponent(ideaId)}`;
export const PROCESS_PATH = ideaId => `/api/ideas/list/${encodeURIComponent(ideaId)}/process?mode=live`;
export const SIZE_PATH = '/api/ideas/risk-budget/size';

/** T-4171 (live 19 Nov 2026: '▲ Buy' led a put idea, an up arrow on a bearish trade): what the case head says you do.
 *  An option names what is bought or sold ('Buy put', 'Sell call') with no arrow, because the trade's side and the
 *  market's direction differ for a put; a stock keeps its arrow ('▲ Buy', '▼ Sell'). '' without a side. */
export function sideWords(side, optionType) {
  if (!side) return '';
  const sell = String(side).toUpperCase() === 'SELL';
  const type = String(optionType || '').toUpperCase();
  if (type === 'CE' || type === 'PE') return `${sell ? 'Sell' : 'Buy'} ${type === 'CE' ? 'call' : 'put'}`;
  return sell ? '▼ Sell' : '▲ Buy';
}

/** The idea's event id of a Desk row ("idea:E1" -> "E1"); null for another kind of row. */
export function eventIdOf(row) {
  if (!row || row.kind !== 'idea') return null;
  const m = /^idea:(.+)$/.exec(String(row.key || ''));
  return m ? m[1] : null;
}

// the old Desk's card order (desk-view.js CARD_ORDER) and names (CARD_NAMES)
// T-3828 (owner 17 Nov 2026, the MIDCPNIFTY card: 'Against the plan ... not yet' and the type's negative record sat at the
// bottom while the head said Act now): what speaks against the idea comes right after the decision, before sizing
// T-4237 (owner 19 Nov 2026): the signal card (where and when the breakout happened, the rule, the lag) comes with the decision
export const CARD_ORDER = Object.freeze(['decision', 'signal', 'plan', 'past', 'size', 'levels', 'exit-liquidity', 'strike', 'events', 'ai', 'process']);
export const CARD_NAMES = Object.freeze({decision: 'Decision', signal: 'Signal and chart', size: 'Money needed per lot', levels: 'Trade levels',
  'exit-liquidity': 'Exit liquidity', plan: 'Against the plan', past: 'Past results', strike: 'Option strike context',
  events: "This idea's alerts", ai: 'AI note', process: 'Your process note'});
// the urgency band of each card (act now: decide, what speaks against it, size; watch: levels; information: the rest)
const URGENCY = Object.freeze({decision: 'act', signal: 'act', plan: 'act', past: 'act', size: 'act', levels: 'watch', 'exit-liquidity': 'watch'});
const BAND_RANK = Object.freeze({act: 0, watch: 1, info: 2});
/** T-3923 (live 17 Nov 2026: a Watch idea's Money card wore the badge "Act now"): a case card is never more urgent
 *  than its idea's band on the list. `band`: the selected row's served band; unknown = the card's own urgency. */
export function urgencyOf(id, band = null) {
  const own = URGENCY[id] || 'info';
  const rank = BAND_RANK[String(band)];
  return rank !== undefined && rank > BAND_RANK[own] ? String(band) : own;
}

/** The Size card's title by what the idea is sized in: a stock in shares (the server's sizing `unit`), else lots. */
export const sizeTitle = unit => (unit === 'share' || unit === 'shares' ? 'Money needed per share' : CARD_NAMES.size);

/** The card ids this idea's case shows, in order: the served cards plus the page's own (size, strike, ai, process). */
export function caseCardIds(idea) {
  if (!idea) return [];
  const ids = new Set((Array.isArray(idea.cards) ? idea.cards : []).map(c => c && c.id).filter(Boolean));
  if (idea.trigger) ids.add('signal');   // T-4237: served for an entry idea (core/ideas/desk_view_trigger.py)
  if (idea.size) ids.add('size');
  if (idea.strike) ids.add('strike');
  if (idea.idea_id) { ids.add('ai'); ids.add('process'); }
  return CARD_ORDER.filter(id => ids.has(id));
}

/** One served card by id, or null. */
export const servedCard = (idea, id) => (Array.isArray(idea?.cards) ? idea.cards.find(c => c && c.id === id) || null : null);

/** Every word the served case draws (the screen-words test: no ticket numbers or internal codes). */
export function caseStrings(idea) {
  const out = [idea?.head?.label, idea?.head?.expiry];
  for (const c of Array.isArray(idea?.cards) ? idea.cards : []) {
    out.push(c.title, c.text, c.note, c.lapse, c.verdict?.text);
    for (const r of c.rows || []) out.push(r.label, r.value, r.sub);
    for (const a of c.answers || []) out.push(a.question, a.text);
    for (const n of c.notes || []) out.push(n.text);
    for (const e of c.items || []) out.push(e.text);
  }
  const t = idea?.trigger;
  if (t) out.push(t.lines?.rule, t.lines?.signal, t.late?.word, t.late?.why);   // T-4237
  return out.filter(Boolean);
}

// ── the old Desk's keys (desk-view.js KEY_HELP / deskKeyOf / keyHelpLines / typingIn), moved back ──
export const KEY_HELP = Object.freeze([['j / ↓, k / ↑', 'next / previous row'], ['Enter', "open the selected idea's details"],
  ['1 … 9', "bring the idea's card in that place into view (flash): 1 is the first card shown"],
  ['Esc', 'clear the flash · back to the list · close the chart or a popover'], ['c', 'copy the Kite symbol'],
  ['f', 'open the chart (reference only)'], ['g then 1-3', 'jump to a section: 1 Act now, 2 Watch, 3 Info'], ['?', 'this sheet']]);

// T-3937 (help sheet: 'bring the The option trade card', keys for 9 of 14 cards): a card is named as titled, in quotes
// (no doubled article), and the cards past the ninth are listed as having no number key
export function keyHelpLines(cardTitles) {
  const all = (cardTitles || []).map(t => String(t || '').trim()).filter(Boolean);
  const titles = all.slice(0, 9), rest = all.slice(9);
  const cards = titles.length ? [...titles.map((t, i) => [String(i + 1), `bring “${t}” into view (flash)`]),
    ...(rest.length ? [[`${titles.length + 1} …`, `no number key for ${rest.map(t => `“${t}”`).join(', ')}: scroll to ${rest.length === 1 ? 'it' : 'them'}`]] : [])]
    : [['1 … 9', 'with a row selected, bring its cards into view (flash) in the order shown: select a row first to see their names here']];
  return KEY_HELP.flatMap(line => (/^1 … \d$/.test(line[0]) ? cards : [line]));
}

export const typingIn = t => Boolean(t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || '') || t.isContentEditable));

export function deskKeyOf(k, gPending) {
  if (gPending && /^[1-3]$/.test(k)) return {id: 'lane', n: Number(k)};
  if (/^[1-9]$/.test(k)) return {id: 'card', n: Number(k)};
  if (k === 'j' || k === 'ArrowDown') return {id: 'move', dir: 1};
  if (k === 'k' || k === 'ArrowUp') return {id: 'move', dir: -1};
  if (k === 'Enter') return {id: 'enter'};
  if (k === 'c') return {id: 'copy'};
  if (k === 'f' || k === 'F') return {id: 'chart'};
  if (k === 'g') return {id: 'g'};
  if (k === '?') return {id: 'help'};
  return null;
}

/** The next / previous row key in the list's order (rows: the flat list as shown); the first row when none is selected. */
export function neighbour(rows, selected, dir) {
  const keys = (rows || []).map(r => r.key);
  if (!keys.length) return null;
  const i = keys.indexOf(selected);
  if (i < 0) return keys[0];
  return keys[Math.max(0, Math.min(keys.length - 1, i + dir))];
}
