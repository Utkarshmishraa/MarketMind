// T-2764 / T-2959: a held leg's or holding's expected change at the GIFT NIFTY implied open, in words (every figure is
// the trades service's at_open block, RESEARCH, advisory only). Moved out of the retired Trades model (owner 8 Nov
// 2026, Trades rebuild): Holdings reads it; nothing here estimates anything.
import {displayNameOf, fmtInt, isNum} from '@/lib/personal-trades';
import {plainText} from '@/lib/plain-basis';
import {fixed, sentenceMoney, signedNumber} from '@/lib/ui-core/money.js';
import {istDate} from '@/lib/ist-format';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const num = (v: unknown): number | null => (isNum(v) ? Number(v) : null);
const isOption = (p: Served = {}): boolean => String(p.kind || '').toUpperCase() === 'OPTION' || ['CE', 'PE'].includes(String(p.option_type || '').toUpperCase());

/**
 * T-2764 (owner 4 Nov; few words 5 Nov 02:00): a held leg's expected change at the GIFT NIFTY implied open, as the
 * Tracker served it (trades.at_open; every figure is the server's): ONE figure "At open ≈ +₹4,200" when valued (owner
 * 5 Nov 03:00: three figures on a card read as a sum), tone up/down. Owner 5 Nov 03:08: the tooltip is ONE plain
 * sentence with the same numbers: "If NIFTY opens ~+1.7% from its 4 Nov close (23,960.60), this option likely changes
 * by about +₹21,980 (between +₹8,217 and +₹37,170). Option model with IV 14.4% (from entry). ..." (the leg `p` names
 * the underlying and the kind); a beta-1 leg adds that it assumes the move of NIFTY. Not valued: {valued: false, text
 * "At open —"} with the reason as the tooltip (the list card then shows nothing). No estimate = null. Advisory only.
 */
const IV_WORDS: Record<string, string> = {'entry IV of the rule levels': 'from entry', 'IV from last option price': "from the option's last price"};
const gapWords = (gap: unknown): string => (isNum(gap) ? `~${signedNumber(gap, 1, '%')}` : 'as GIFT NIFTY implies');
const researchEnd = (label: unknown): string => `Research estimate${/APPROXIMATE/i.test(String(label || '')) ? ' (approximate basis)' : ''}; advisory only.`;
export type AtOpenText = {valued: boolean; text: string; label: string; title: string; tone?: 'up' | 'down'};
export function atOpenText(a: Served | null | undefined, p: Served = {}): AtOpenText | null {
  if (!a || typeof a !== 'object') return null;
  const label = a.label || 'RESEARCH';
  if (!isNum(a.rupees)) {
    const why = a.unavailable || (a.legs_not_valued ? `${fmtInt(a.legs_not_valued)} held leg${a.legs_not_valued === 1 ? '' : 's'} could not be valued` : '');
    return why ? {valued: false, text: 'At open —', label, title: `At the open: not estimated (${plainText(why)}). ${researchEnd(label)}`} : null;
  }
  const r = Array.isArray(a.range_rupees) && a.range_rupees.length === 2 && a.range_rupees.every(isNum) ? a.range_rupees : null;
  const inp = a.inputs || {};
  const kindCode = String(p.kind || '').toUpperCase();
  const kind = isOption(p) ? 'option' : kindCode === 'FUTURE' ? 'future' : kindCode === 'EQUITY' ? 'stock' : 'position';
  const under = p.underlying || (kind === 'stock' ? displayNameOf(p) : '') || '';
  const nifty = !under || /^NIFTY( 50)?$/i.test(String(under));   // no underlying named: NIFTY's own move is the sentence
  const from = !isNum(inp.spot) ? '' : inp.spot_kind === 'close' && inp.spot_date ? ` from its ${istDate(inp.spot_date)} close (${fixed(inp.spot)})`
    : inp.spot_kind === 'live' ? ` from its live price (${fixed(inp.spot)})` : ` from its last traded price (${fixed(inp.spot)})`;
  // T-2813 (5 Nov gap study): a measured beta says how much of NIFTY's gap the underlying takes; none = assumed the same
  const measured = !nifty && isNum(a.beta) && a.beta !== 1;
  const how = measured ? `moves about ${fixed(a.beta, 2)}× as much` : 'moves the same';
  const move = nifty ? `If NIFTY opens ${gapWords(a.gap_pct)}${from}` : `If NIFTY opens ${gapWords(a.gap_pct)} and ${under} ${how}${from}`;
  const range = r ? ` (between ${sentenceMoney(r[0], {sign: true})} and ${sentenceMoney(r[1], {sign: true})})` : '';
  const model = kind === 'option' && isNum(inp.iv) ? ` Option model with IV ${fixed(Number(inp.iv) * 100, 1)}% (${IV_WORDS[inp.iv_source] || plainText(inp.iv_source || 'source not given')}).`
    : kind === 'future' ? ' A future moves point for point with its underlying.' : '';
  const note = measured ? ` Ratio measured from ${under}'s opens over 2 years (RESEARCH)${a.assumption ? `; ${plainText(a.assumption)}` : ''}.` : '';
  const low = /explains little/i.test(String(a.assumption || ''));
  const beta = measured ? note : !nifty && a.assumption ? (low ? ` ${plainText(a.assumption)}.` : ` Assumes ${under} moves like NIFTY (no beta is measured).`) : '';
  return {valued: true, text: `At open ≈ ${sentenceMoney(a.rupees, {sign: true})}`, label,
    tone: Number(a.rupees) > 0 ? 'up' : Number(a.rupees) < 0 ? 'down' : undefined,
    title: `${move}, this ${kind} likely changes by about ${sentenceMoney(a.rupees, {sign: true})}${range}.${model}${beta} ${researchEnd(label)}`};
}

/** Owner 5 Nov 03:08: the book's expected-open tooltip, ONE sentence with the line's numbers (the Tracker's at_open
 * block): "If NIFTY opens ~+1.7% (GIFT NIFTY, approximate): your 4 held legs change by about +₹1,03,424, likely between
 * +₹35,993 and +₹1,85,751. Research estimate, not scored yet; advisory only." No estimate: its reason. */
// T-2959: `noun` names what the block values: the Trades book's "held leg" or the Holdings page's "holding"
export function atOpenBookTitle(g: Served | null | undefined, {noun = 'held leg'}: {noun?: string} = {}): string {
  if (!g || typeof g !== 'object') return '';
  if (g.status !== 'OK' || !isNum(g.implied_gap_pct)) return plainText(g.reason || g.line || '');
  const approx = /APPROXIMATE/i.test(`${g.basis_source || ''} ${g.label || ''}`);
  const head = `If NIFTY opens ${gapWords(g.implied_gap_pct)} (GIFT NIFTY${approx ? ', approximate' : ''})`;
  const n = num(g.legs_valued) ?? 0, skipped = num(g.legs_not_valued) ?? 0, beta = num(g.legs_assumed_beta) ?? 0;
  const r = Array.isArray(g.range_rupees) && g.range_rupees.length === 2 && g.range_rupees.every(isNum) ? g.range_rupees : null;
  const one = String(noun).split(' ').pop();   // "leg" / "holding" for the could-not-be-valued count
  const money = isNum(g.rupees) ? `: your ${fmtInt(n)} ${noun}${n === 1 ? '' : 's'} change${n === 1 ? 's' : ''} by about ${sentenceMoney(g.rupees, {sign: true})}${r ? `, likely between ${sentenceMoney(r[0], {sign: true})} and ${sentenceMoney(r[1], {sign: true})}` : ''}.`
    : `: none of your ${noun}s could be valued.`;
  const s = g.summary || {};
  const scored = !isNum(s.sessions) || !s.sessions ? 'not scored yet'
    : isNum(s.proven_after_sessions) && s.sessions < s.proven_after_sessions ? `scored on ${fmtInt(s.sessions)} of ${fmtInt(s.proven_after_sessions)} sessions` : `scored on ${fmtInt(s.sessions)} sessions`;
  return [`${head}${money}`, beta ? `${fmtInt(beta)} of them assume${beta === 1 ? 's' : ''} the underlying moves like NIFTY.` : '',
    isNum(g.rupees) && skipped ? `${fmtInt(skipped)} ${one}${skipped === 1 ? '' : 's'} could not be valued.` : '',
    `Research estimate, ${scored}; advisory only.`].filter(Boolean).join(' ');
}
