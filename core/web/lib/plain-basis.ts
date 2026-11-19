// T-1433: the Trade Tracker labels every figure with an internal basis code. The trader reads one plain sentence;
// the raw label stays available only as a hover tooltip (title). T-1473: the words come from the one shared map
// (lib/ui-core/plain-words.js, also used by the Desk); this file only adds the "a label that starts with a basis code
// becomes that code's sentence" rule of the Tracker's basis strings.
import {CODES, ID_SOURCE as ID, STATUS_WORDS, plainText as wordsOf} from '@/lib/ui-core/plain-words.js';

const BASIS_CODES = ['SINCE_ENTRY_FILLS_FIFO_V1', 'TODAY_CARRY_AT_PREV_CLOSE_FILLS_FIFO_V1', 'TODAY_OPENED_TODAY_FILLS_FIFO_V1',
  'FILLS_FIFO_V1', 'MIA_ESTIMATE_COSTS_YAML'];
const FORMULAS = [
  ['net_since_entry = gross_since_entry - charges_since_entry', 'Net is gross minus charges'],
  ['net_today = pnl_today - charges_today', "Net today is today's profit or loss minus today's charges"],
];
const sentence = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);
// T-1506: decision and ticket ids in a Tracker text ("(D-001)", "; T-400", "T-391.BE4:") are for developers; the trader's
// line drops them and the tooltip keeps the raw text. Raw status words ("UNKNOWN: no stop set") are said in words by the
// shared plainText (T-1728).
const IDS_RX = new RegExp(String.raw`\s*\((?:${ID}(?:[,;/]\s*)?)+\)|\s*[;,]?\s*${ID}:?`, 'g');
export const withoutIds = (s: unknown): string => String(s).replace(IDS_RX, '').trim();

/** {text, title}: a plain sentence for a basis or reason string; title keeps the raw label when it was rewritten. */
export function plainBasis(raw: unknown): {text: string; title: string | undefined} {
  const s = raw == null ? '' : String(raw).trim();
  if (!s) return {text: '', title: undefined};
  const code = BASIS_CODES.find(c => s.startsWith(c));
  const formula = FORMULAS.find(([f]) => s.startsWith(f));
  let text = code ? sentence((CODES as Record<string, string>)[code]) : formula ? formula[1] : s;
  text = withoutIds(wordsOf(text.replace(/risk_inputs\.entry_charges\s*\/\s*partial_exit_charges/g, 'entry and part-exit charges')));
  if ((STATUS_WORDS as Record<string, string>)[(/^[A-Z]+\b/.exec(s) || [''])[0]]) text = sentence(text);   // a Tracker line that starts with a status word
  return {text, title: text === s ? undefined : s};
}

/** Plain text only, for sentences built into longer strings. */
export const plainText = (raw: unknown): string => plainBasis(raw).text;
