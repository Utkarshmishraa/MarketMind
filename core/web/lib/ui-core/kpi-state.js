// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// T-1397 (T-1394 section 3.2, T-1361 R6): the ONE KPI colour-state rule for web and Desk. Pure ES module (no DOM, no
// fetch, no imports; the Desk loads it as /ui-core/kpi-state.js, wired in B3).
//
// States (the one colour language; the word is always shown too, never colour alone):
//   ok   green  fine / in your favour      act  amber  careful / stale
//   crit red    money at risk / against    dec  purple to decide
//   info grey   information (default)
// kpiState({value, age, rules}) -> {state, word, greyed}
//   age: the result of ageOf(); 'unavailable' -> info "Not available" (greyed), 'stale' -> act "STALE" (greyed), both
//   win over the rules because an old number must not look fine.
//   rules: [{op, value, state, word?}] checked in order on a numeric value, the first match wins; op is one of
//   '>', '>=', '<', '<=', '==', '!='. No match (or value not a number) -> info. The page config owns the rules.
// changeTone(change, kind): 'price' -> 'up' / 'down' (blue / orange, with a sign), 'money' -> 'ok' / 'crit'.

export const STATES = Object.freeze(['ok', 'act', 'crit', 'dec', 'info']);
export const STATE_WORDS = Object.freeze({ok: 'Fine', act: 'Careful', crit: 'At risk', dec: 'To decide', info: 'Info'});

const OPS = {
  '>': (a, b) => a > b, '>=': (a, b) => a >= b, '<': (a, b) => a < b, '<=': (a, b) => a <= b,
  '==': (a, b) => a === b, '!=': (a, b) => a !== b,
};
const isNum = v => typeof v === 'number' && Number.isFinite(v);

export function kpiState({value, age, rules = []} = {}) {
  if (age && age.state === 'unavailable') return {state: 'info', word: 'Not available', greyed: true};
  if (age && age.state === 'stale') return {state: 'act', word: 'STALE', greyed: true};
  if (isNum(value)) {
    for (const rule of rules) {
      const test = OPS[rule.op];
      if (!test) throw new Error(`kpiState: unknown op ${rule.op}`);
      if (!STATES.includes(rule.state)) throw new Error(`kpiState: unknown state ${rule.state}`);
      if (test(value, rule.value)) return {state: rule.state, word: rule.word || STATE_WORDS[rule.state], greyed: false};
    }
  }
  return {state: 'info', word: STATE_WORDS.info, greyed: false};
}

export function changeTone(change, kind = 'price') {
  if (!isNum(change) || change === 0) return 'info';
  if (kind === 'money') return change > 0 ? 'ok' : 'crit';
  return change > 0 ? 'up' : 'down';
}
