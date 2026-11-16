// Owner 8 Nov 2026 (Trades rebuild): how the Trades page says the service's numbers. Formatting only: every figure is
// the trades service's (core/trades/view_parts.py); a missing one is a dash with its reason behind the ?.
import {exactMoney, fixed, signedNumber} from '@/lib/ui-core/money.js';
import {durationText} from '@/lib/ui-core/age.js';
import {istClock, istDateWeekday} from '@/lib/ist-format';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
export const DASH = '—';

export const amount = v => (isNum(v) ? exactMoney(v, {sign: true}) : DASH);
export const price = v => (isNum(v) ? fixed(v) : DASH);
export const changePct = v => (isNum(v) ? signedNumber(v, 1, '%') : DASH);
export const rMult = v => (isNum(v) ? `${signedNumber(v, 2)} R` : DASH);
export const tone = v => (!isNum(v) || v === 0 ? undefined : v > 0 ? 'up' : 'down');
export const qtyText = row => [isNum(row.lots) && row.lots > 0 ? `${row.lots} lot${row.lots === 1 ? '' : 's'}` : '',
  isNum(row.qty) ? `${Math.abs(row.qty)} qty` : ''].filter(Boolean).join(' · ') || DASH;

/** "1 h 20 m" held since `openedAt` (display arithmetic on two times; the service sends the opening time). */
export function heldText(openedAt, now) {
  const at = Date.parse(openedAt || '');
  return Number.isFinite(at) && Number.isFinite(now) && now >= at ? durationText(Math.floor((now - at) / 1000)) : DASH;
}

/** The clock time today; on another day its weekday and date before the time. */
export function whenText(iso, now) {
  if (!iso) return DASH;
  const day = istDateWeekday(iso), today = istDateWeekday(now);
  return day && day !== today ? `${day} ${istClock(iso)}` : istClock(iso) || DASH;
}

// UI spec TO5 (16 Nov: "NIFTY 17th w NOV 25200 CE" wrapped over 4 lines in the 320 px list): the list row says the
// contract short ("NIFTY 17 Nov 25200 Call"); Kite's own display name (core/shared/contracts/kite_names.py) stays in the
// row's tooltip. Anything that is not a Kite option name (a stock, a future) is unchanged.
const MONTH_WORDS = {JAN: 'Jan', FEB: 'Feb', MAR: 'Mar', APR: 'Apr', MAY: 'May', JUN: 'Jun', JUL: 'Jul', AUG: 'Aug', SEP: 'Sep', OCT: 'Oct', NOV: 'Nov', DEC: 'Dec'};
const SIDE_WORDS = {CE: 'Call', PE: 'Put'};
const WEEKLY_NAME = /^(\S+) (\d{1,2})(?:st|nd|rd|th) w ([A-Z]{3}) (\d+(?:\.\d+)?) (CE|PE)\b(.*)$/;
const MONTHLY_NAME = /^(\S+) ([A-Z]{3}) (\d+(?:\.\d+)?) (CE|PE)\b(.*)$/;
/** "NIFTY 17th w NOV 25200 CE" -> "NIFTY 17 Nov 25200 Call"; "NIFTY NOV 25200 PE" -> "NIFTY Nov 25200 Put". */
export function shortContract(name) {
  const s = String(name || '');
  const w = WEEKLY_NAME.exec(s);
  if (w && MONTH_WORDS[w[3]]) return `${w[1]} ${Number(w[2])} ${MONTH_WORDS[w[3]]} ${w[4]} ${SIDE_WORDS[w[5]]}${w[6]}`;
  const m = MONTHLY_NAME.exec(s);
  if (m && MONTH_WORDS[m[2]]) return `${m[1]} ${MONTH_WORDS[m[2]]} ${m[3]} ${SIDE_WORDS[m[4]]}${m[5]}`;
  return s;
}

/** Keep the gains, in a few words: "trail stop to 182.00 (locks +₹4,300.00)" (the service's stop and figure). */
export function keepText(k) {
  if (!k) return '';
  const locks = isNum(k.locks) ? ` (locks ${amount(k.locks)})` : '';
  return k.word === 'trail' ? `trail stop to ${price(k.stop)}${locks}` : k.word === 'locked' ? `stop ${price(k.stop)} keeps a gain${locks}`
    : 'book part at the target';
}

/** The status word's tone for its chip. */
const WORD_TONES = {'stop hit': 'crit', 'no stop': 'act', stale: 'act', protection: 'info', hedged: 'info', expired: 'info', 'target hit': 'ok', 'targets hit': 'ok', hold: 'info',
  won: 'ok', lost: 'crit', flat: 'info', 'sold from holdings': 'info', 'not known': 'act', match: 'ok', differences: 'crit', 'not compared': 'info',
  'could not be read': 'act', ok: 'ok', failing: 'crit', 'not read yet': 'act', live: 'ok', 'last close': 'info',
  'last trade': 'info', delayed: 'act', up: 'ok', down: 'crit', estimate: 'info', 'not available': 'info',
  trail: 'ok', locked: 'ok', 'book part': 'ok', with: 'ok', against: 'act', 'no lean': 'info', 'not in Kite': 'crit', 'not in record': 'crit', differs: 'crit', remainder: 'act'};
export const wordTone = word => WORD_TONES[word] || 'info';
