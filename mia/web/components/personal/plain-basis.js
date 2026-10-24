// T-1433: the Trade Tracker labels every figure with an internal basis code. The trader reads one plain sentence;
// the raw label stays available only as a hover tooltip (title). T-1473: the words come from the one shared map
// (lib/ui-core/plain-words.js, also used by the Desk); this file only adds the "a label that starts with a basis code
// becomes that code's sentence" rule of the Tracker's basis strings.
import {CODES, plainText as wordsOf} from '@/lib/plain-words';

const BASIS_CODES = ['SINCE_ENTRY_FILLS_FIFO_V1', 'TODAY_CARRY_AT_PREV_CLOSE_FILLS_FIFO_V1', 'TODAY_OPENED_TODAY_FILLS_FIFO_V1',
  'FILLS_FIFO_V1', 'MIA_ESTIMATE_COSTS_YAML'];
const FORMULAS = [
  ['net_since_entry = gross_since_entry - charges_since_entry', 'Net is gross minus charges'],
  ['net_today = pnl_today - charges_today', "Net today is today's profit or loss minus today's charges"],
];
const sentence = s => s.charAt(0).toUpperCase() + s.slice(1);
// T-1506: decision and ticket ids in a Tracker text ("(D-001)", "; T-400", "T-391.BE4:") are for developers; the trader's
// line drops them and the tooltip keeps the raw text.
const ID = String.raw`\b[TD]-\d{3,}(?:\.[A-Z0-9]+)?\b`;
const IDS_RX = new RegExp(String.raw`\s*\((?:${ID}(?:[,;/]\s*)?)+\)|\s*[;,]?\s*${ID}:?`, 'g');
export const withoutIds = s => String(s).replace(IDS_RX, '').trim();
// T-1506: the Tracker's raw status words ("UNKNOWN: no stop set") in the page's words (components/personal/model.js)
const STATUS_WORDS = {UNAVAILABLE: 'not available', UNKNOWN: 'not known', UNVERIFIED: 'not verified'};
const STATUS_RX = /\b(UNAVAILABLE|UNKNOWN|UNVERIFIED)\b/g;
const statusWords = s => s.replace(STATUS_RX, (w, _code, at) => (at === 0 ? sentence(STATUS_WORDS[w]) : STATUS_WORDS[w]));

/** {text, title}: a plain sentence for a basis or reason string; title keeps the raw label when it was rewritten. */
export function plainBasis(raw) {
  const s = raw == null ? '' : String(raw).trim();
  if (!s) return {text: '', title: undefined};
  const code = BASIS_CODES.find(c => s.startsWith(c));
  const formula = FORMULAS.find(([f]) => s.startsWith(f));
  let text = code ? sentence(CODES[code]) : formula ? formula[1] : s;
  text = statusWords(withoutIds(wordsOf(text.replace(/risk_inputs\.entry_charges\s*\/\s*partial_exit_charges/g, 'entry and part-exit charges'))));
  return {text, title: text === s ? undefined : s};
}

/** Plain text only, for sentences built into longer strings. */
export const plainText = raw => plainBasis(raw).text;
