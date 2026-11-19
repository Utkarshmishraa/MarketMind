// the System page printed every block setting
// as raw JSON ({"mode": "apply", "step_r": 0.5, ...}) and lists of records as a cut-off JSON string. A setting value is
// now shown as plain words: one "name: value" line per field, lists as their names with a count. Pure; unit-tested.

const NAME_FIELDS = ['label', 'name', 'display_name', 'instrument_id', 'symbol', 'id', 'kind'];
const MAX_NAMES = 8;

// T-3963 (live 17 Nov 2026, Every setting: 'hold ist start cm cas.open-60m · end FO.close+15m', 'ai extract'): a field
// name reads as words ("hold_ist" is a window in IST, "ai" is AI), and a session-schedule anchor inside a block (the
// server resolves only a setting's top-level anchors to a clock time) reads as what it means, never as its code.
const FIELD_WORDS = {ai: 'AI', ist: '(IST)', oi: 'OI', iv: 'IV', pcr: 'PCR', vix: 'VIX', id: 'ID', url: 'URL', gtt: 'GTT', nse: 'NSE', bse: 'BSE'};
/** "min_days_to_expiry" -> "min days to expiry"; "hold_ist" -> "hold (IST)"; "S1_TSMOM" stays as written (an id, not a field name). */
export function fieldWords(key) {
  const text = String(key ?? '');
  if (/^[A-Z0-9_]+$/.test(text)) return text;
  return text.replace(/[_]+/g, ' ').replace(/\s+/g, ' ').trim().split(' ').map(w => FIELD_WORDS[w] || w).join(' ');
}

const ANCHOR = /^(CM_CAS|CM_NONCAS|FO|INDEX)\.(open|close|official_close)(?:\s*([+-])\s*(\d{1,3})m)?$/;
const ANCHOR_SEGMENT = {CM_CAS: 'cash market', CM_NONCAS: 'cash market (stocks without a closing auction)', FO: 'F&O', INDEX: 'index'};
const ANCHOR_EDGE = {open: 'open', close: 'close', official_close: 'official close'};
/** 'CM_CAS.open-60m' -> '60 min before the cash market open'; 'FO.close' -> 'the F&O close'; null for anything else. */
export function anchorWords(value) {
  const m = typeof value === 'string' ? ANCHOR.exec(value.trim()) : null;
  if (!m) return null;
  const point = `the ${ANCHOR_SEGMENT[m[1]]} ${ANCHOR_EDGE[m[2]]}`;
  return m[3] ? `${Number(m[4])} min ${m[3] === '-' ? 'before' : 'after'} ${point}` : point;
}

function scalar(value) {
  if (value === null || value === undefined || value === '') return 'not set';
  if (value === true) return 'yes';
  if (value === false) return 'no';
  return anchorWords(value) || String(value);
}

function itemName(item) {
  if (item === null || typeof item !== 'object') return scalar(item);
  for (const field of NAME_FIELDS) if (item[field] !== undefined && item[field] !== null && item[field] !== '') {
    return item.date && field !== 'date' ? `${item.date} ${item[field]}` : String(item[field]);
  }
  return `${Object.keys(item).length} fields`;
}

/** One value as one short line (nested blocks inline, lists by name). */
export function inlineText(value) {
  if (Array.isArray(value)) {
    if (!value.length) return 'none';
    if (value.every(v => v === null || typeof v !== 'object')) return value.map(scalar).join(', ');
    const names = value.slice(0, MAX_NAMES).map(itemName).join(', ');
    return `${value.length} items: ${names}${value.length > MAX_NAMES ? ', …' : ''}`;
  }
  if (value && typeof value === 'object') {
    const entries = Object.entries(value);
    if (!entries.length) return 'none';
    return entries.map(([k, v]) => `${fieldWords(k)}: ${inlineText(v)}`).join(' · ');
  }
  return scalar(value);
}

/** {text, lines}: lines is [[field, value], ...] for a block setting (one line per field), else null. */
export function readableValue(value) {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    const lines = Object.entries(value).map(([k, v]) => [fieldWords(k), inlineText(v)]);
    return {text: lines.map(([k, v]) => `${k}: ${v}`).join('; '), lines: lines.length ? lines : null};
  }
  return {text: inlineText(value), lines: null};
}
