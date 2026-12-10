// T-1473: the web's door to the ONE plain-words map (lib/ui-core/plain-words.js, shared with the Desk as
// /ui-core/plain-words.js). plainText(s) for a sentence, plainCode(c) for one code, plain(s) -> {text, title} where title
// keeps the raw code for the tooltip. Display only: no status value, trading value or rule changes here.
//
// UI refinement X10 (review of 16 Nov 2026: scenario codes S1 / B2, family keys orb60 / st30, run ids, job names, GTT
// states, ticket ids and file paths on screen): the ONE display-name map for names the servers send. Every page calls
//   displayName(kind, key, fallback)   kind = 'scenario' | 'family' | 'job' | 'gtt' | 'task' | 'model' | 'run'
//   scenarioName / familyName / jobName / gttWords / taskName / modelName / runTitle   (the same, one kind each)
// and the rendered-text guard (tests/ui-wp1-screen-guard.test.jsx) holds every page model to SCREEN_GUARD, the one
// list of what never reaches a screen. Other builders send new names to the foundations owner (WP-1); they never keep
// a map of their own. Display only: the key stays the title tooltip where a page wants it.
import {CODES as CORE_CODES, SCREEN_FORBIDDEN_SOURCE, plainText} from './ui-core/plain-words.js';
import {dayWords} from './ist-format.js';

export {CODES, internalTokens, plain, plainCode, plainLabel, plainText, statusWord} from './ui-core/plain-words.js';

// options-lane scenarios (core/config/ideas.yaml option_lane.scenarios): the code is never on screen
type Words = Record<string, string>;
const SCENARIOS: Words = {
  B1: 'Uptrend rule', R: 'Sideways rule', D: 'Downtrend rule', B2: 'Bullish pullback', B3: 'Bullish breakout or reversal',
  S1: 'Bearish trend day', S2A: 'Pullback short in a rising market', S2B: 'Pullback completion', S3: 'Bearish breakdown',
  R1: 'Range mean reversion', R2: 'Consolidation breakout', R3: 'Failed breakout', T1: 'Transition policy',
};

// after-close and through-the-day job names, as the servers send them (lower case, after "After-close: ")
const JOBS: Words = {
  'bar parity': 'Price bars check', 'capture recover': 'Capture repair', 'family ladder': 'Idea-type ranking',
  'lane challenger': 'Options lane challenger test', 'second opinion retrain': 'AI second opinion retraining',
  'pullback prompt eval': 'AI pullback read check', 'f&o eod load': 'F&O end-of-day load', 'fo eod load': 'F&O end-of-day load',
  'f&o bhavcopy fetch': 'F&O daily price file fetch', 'fo bhavcopy fetch': 'F&O daily price file fetch',
  'backtest run': 'Backtest run', 'knowledge refresh': 'AI library refresh', 'research rules': 'Research rules run',
  'news briefing': 'News briefing', 'paper ledger': 'Paper trades update', 'holding review': 'Holdings review',
};

// Kite GTT states (the trades service's gtt plan state)
const GTT: Words = {
  no_matching_active_exit: 'No Kite GTT exit found for this position', active: 'GTT set on Kite', triggered: 'GTT triggered',
  cancelled: 'GTT cancelled', expired: 'GTT expired', rejected: 'GTT rejected by Kite', deleted: 'GTT deleted', disabled: 'GTT switched off',
  matching_active_exit: 'GTT exit set on Kite', no_gtt: 'No GTT on Kite',
};

// AI task ids (the ai service's task registry and request capabilities)
const TASKS: Words = {
  'market-explain-decision': 'Explaining an idea', 'knowledge-publish': 'Publishing knowledge', 'text-generation': 'Writing text',
  'news-summary': 'News summaries', 'market-debrief': 'Day debrief',
  'market/answer_question': 'Idea answers and explanations', 'market/explain_decision': 'Explaining a decision',
  'text/generate': 'Writing text', 'knowledge/intake': 'Reading ideas evidence into the library',
  'knowledge/publish': 'Publishing knowledge', 'knowledge/search': 'Library searches', 'knowledge/purge': 'Library clean-up',
  'market pullback read': 'Pullback read', 'market-pullback-read': 'Pullback read', 'market/pullback_read': 'Pullback read',
  'knowledge refresh': 'Library refresh', knowledge_refresh: 'Library refresh', 'news briefing': 'News briefing',
  news_briefing: 'News briefing', 'news-briefing': 'News briefing',
};

const INDEX: Words = {nifty: 'NIFTY', banknifty: 'BANKNIFTY', finnifty: 'FINNIFTY', midcpnifty: 'MIDCPNIFTY', sensex: 'SENSEX', niftynxt50: 'NIFTYNXT50'};
const SIDE: Words = {ce: 'call', pe: 'put'};

const clean = (s: unknown): string => String(s ?? '').trim();
const cap = (s: string): string => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

/** A scenario code -> its plain name (`fallback`: the server's own name, parentheses dropped). */
export function scenarioName(code: unknown, fallback: unknown = ''): string {
  const k = clean(code).toUpperCase();
  if (SCENARIOS[k]) return SCENARIOS[k];
  const f = clean(fallback).replace(/\s*\([^)]*\)/g, '');
  return f || 'Scenario';
}

/** A family / strategy key ('trial_banknifty_st30_ce', 'Trial nifty orb60', 'S02 trend pullback', 'my_dema_10_20_15')
 *  -> 'BANKNIFTY Supertrend 30 min, call (trial)'. A register id of the core map keeps its words. */
export function familyName(key: unknown): string {
  const raw = clean(key);
  if (!raw) return '';
  // T-3963 (live 19 Nov 2026: 'Intraday 44ema pullback' on Research): a server label is the key with spaces, so it is
  // looked up as the key too
  const core = (CORE_CODES as Words)[raw] ?? (CORE_CODES as Words)[raw.toUpperCase()] ?? (CORE_CODES as Words)[raw.toUpperCase().replace(/[\s-]+/g, '_')];
  if (core) return cap(core);
  let words = raw.replace(/[·]/g, ' ').split(/[\s_-]+/).filter(Boolean).map(w => w.toLowerCase());
  const trial = words[0] === 'trial';
  if (trial) words = words.slice(1);
  if (/^s\d{2}$/.test(words[0] || '')) words = words.slice(1);   // research family numbers: S02 trend pullback
  if (words[0] === 'scenario' && words[1]) return scenarioName(words[1]);
  const index = INDEX[words[0]] ? INDEX[words.shift() as string] : '';
  let side = '';
  if (SIDE[words[words.length - 1]]) side = SIDE[words.pop() as string];
  const out: string[] = [];
  for (let i = 0; i < words.length; i += 1) {
    const w = words[i];
    let m: RegExpExecArray | null;
    if ((m = /^st(\d+)$/.exec(w))) out.push(`Supertrend ${m[1]} min`);
    else if ((m = /^orb(\d+)$/.exec(w))) out.push(`${m[1]}-min opening range`);
    else if (w === 'gapdown') out.push('gap-down');
    else if (w === 'gapup') out.push('gap-up');
    else if (w === 'go') out.push('follow-through');
    else if (w === 'vol') out.push('volatility');
    else if (w === 'my') out.push('My');
    else if (w === 'fno') out.push('F&O');
    else if (w === 'dema' || w === 'ema' || w === 'vwap' || w === 'adx' || w === 'rsi') out.push(w.toUpperCase());
    else out.push(w);
  }
  const body = out.join(' ').replace(/\b(\d+) (\d+) (\d+)\b/, '$1 / $2 / $3');
  return `${[index, cap(body)].filter(Boolean).join(' ')}${side ? `, ${side}` : ''}${trial ? ' (trial)' : ''}`.trim();
}

/** A job name ('After-close: bar parity', 'scheduler-bar_parity') -> 'Price bars check'. */
export function jobName(name: unknown): string {
  const s = clean(name).replace(/^scheduler-/, '');
  const prefix = /^after-close:\s*/i.test(s) ? 'After-close: ' : '';
  const key = s.replace(/^after-close:\s*/i, '').replace(/[_-]+/g, ' ').trim().toLowerCase();
  const hit = JOBS[key];
  return hit ? `${prefix}${hit}` : `${prefix}${cap(key)}`;
}

/** A GTT state code -> words. */
export function gttWords(state: unknown): string {
  const k = clean(state).toLowerCase();
  return GTT[k] || cap(k.replace(/_/g, ' '));
}

/** An AI task id -> words. */
export function taskName(task: unknown): string {
  const k = clean(task);
  return TASKS[k] || TASKS[k.toLowerCase()] || cap(k.replace(/[-_/]+/g, ' '));
}

/** A model id ('qwen3:8b') -> 'Qwen 3 (8B) · on this PC'. `where` = where it runs ('' for no place words). */
export function modelName(id: unknown, where: string = 'on this PC'): string {
  const k = clean(id);
  const m = /^([a-z]+?)(\d+(?:\.\d+)?)?:(\d+(?:\.\d+)?)b\b/i.exec(k);
  if (!m) return k;
  const family = cap(m[1].toLowerCase());
  return `${family}${m[2] ? ` ${m[2]}` : ''} (${m[3]}B)${where ? ` · ${where}` : ''}`;
}

/** A run id ('tuning-loop-20261111T195202Z', 'router-parity-2026-11-10', 'lane-qualification-3of4-adx20') -> a plain
 *  title with the day: 'Tuning loop · Wed 11 Nov', 'Router parity · Tue 10 Nov', 'Lane qualification, 3 of 4, ADX 20'. */
export function runTitle(id: unknown): string {
  let s = clean(id);
  if (!s) return '';
  let day = '';
  const stamp = /(\d{4})(\d{2})(\d{2})T\d{6}Z/.exec(s) || /(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (stamp) {
    day = dayWords(`${stamp[1]}-${stamp[2]}-${stamp[3]}`);
    s = s.replace(stamp[0], '');
  }
  const words: string[] = [];
  for (const w of s.split(/[-_\s]+/).filter(Boolean)) {
    let m: RegExpExecArray | null;
    if ((m = /^(\d+)of(\d+)$/i.exec(w))) words.push(`, ${m[1]} of ${m[2]}`);
    else if ((m = /^(adx|rsi|ema|vwap)(\d+)$/i.exec(w))) words.push(`, ${m[1].toUpperCase()} ${m[2]}`);
    else if ((m = /^([a-z]+)(\d+)$/i.exec(w))) words.push(words[words.length - 1] === m[1].toLowerCase() ? m[2] : `${m[1].toLowerCase()} ${m[2]}`);
    else words.push(w.toLowerCase());
  }
  const title = cap(words.join(' ').replace(/ ,/g, ','));
  return day ? `${title} · ${day}` : title;
}

const KINDS: Record<string, (key: unknown, second?: string) => string> = {scenario: scenarioName, family: familyName, job: jobName, gtt: gttWords, task: taskName, model: modelName, run: runTitle};
/** The one entry: displayName('scenario', 'S1') -> 'Bearish trend day'. An unknown kind returns the fallback or the key. */
export function displayName(kind: string, key: unknown, fallback: unknown = ''): string {
  const fn = KINDS[kind];
  if (!fn) return clean(fallback) || clean(key);
  return kind === 'scenario' ? fn(key, fallback as string) : fn(key) || clean(fallback);
}

// UI refinement K1 (review of 16 Nov 2026: ticket numbers T-3584 and source paths core/broker/src/services/...py in the
// Kite API list): a served sentence with its ticket ids dropped and every repository path or source file said as the
// part of MarketMind it belongs to. The raw text stays the caller's tooltip.
const PATH_OWNER: Array<[RegExp, string]> = [[/^core\/broker\b/, 'the broker service'], [/^core\/market_data\b/, 'the market data service'],
  [/^core\/ideas\b/, 'the ideas service'], [/^core\/orchestrator\b/, 'the ideas service'], [/^core\/trades\b/, 'the trades service'],
  [/^core\/collector\b/, 'the collector'], [/^core\/web\b/, 'the web app'], [/^core\/jobs\b|^core\/backtest\b/, 'the night jobs'],
  [/^ai\//, 'the AI service'], [/^core\/config\b/, 'the settings'], [/^(?:scripts|deploy)\//, 'the machine scripts']];
const pathOwner = (path: string): string => (PATH_OWNER.find(([rx]) => rx.test(path)) || [null, 'MarketMind'])[1];
export function withoutCodes<T>(text: T): T | string {
  if (typeof text !== 'string') return text;
  let s = text
    .replace(/\s*\((?:[TD]-\d{3,}(?:\.[A-Z0-9]+)?(?:,\s*)?)+\)/g, '')
    .replace(/\b[TD]-\d{3,}(?:\.[A-Z0-9]+)?:?\s*/g, '')
    .replace(/\b(?:core|ai|scripts|deploy)\/[\w/.-]+/g, m => pathOwner(m))
    .replace(/\b[\w-]+\.(?:py|ts|tsx|jsx|js)\b/g, 'MarketMind code');
  s = s.replace(/\b(the [a-z ]+? service|the collector|MarketMind code)(?:,\s*\1)+/g, '$1');
  return plainText(s).replace(/\s{2,}/g, ' ').replace(/\s+([,.;:])/g, '$1').trim();
}

// What never reaches a screen (UI refinement X9 / X10): the one pattern list every rendered-text guard uses. The base is
// the core sweep (SCREEN_FORBIDDEN_SOURCE: snake_case and SCREAMING codes, ticket ids, /api/ paths, raw status words);
// added: file paths, a core/ path, run stamps, ISO dates and the options-lane scenario codes.
export const SCREEN_GUARD = Object.freeze([
  {name: 'internal code, ticket id or API path', source: SCREEN_FORBIDDEN_SOURCE},
  {name: 'source file path', source: String.raw`\b[\w/.-]+\.(?:py|ts|tsx|jsx|yaml|yml)\b`},
  {name: 'repository path', source: String.raw`\b(?:core|ai|scripts|deploy)/[\w/.-]+`},
  {name: 'run stamp', source: String.raw`\b\d{8}T\d{6}Z\b`},
  {name: 'ISO date', source: String.raw`\b\d{4}-\d{2}-\d{2}\b`},
  {name: 'scenario code', source: String.raw`\b(?:S2A|S2B|[BSR][1-3])\b`},
  {name: 'family key', source: String.raw`\b(?:orb|st)\d{2,3}\b`},
]);
/** Every guard hit in a rendered text: [{name, token}] (empty when the text reads plainly). */
export function screenGuardHits(text: unknown): Array<{name: string; token: string}> {
  const s = String(text || '');
  return SCREEN_GUARD.flatMap(g => (s.match(new RegExp(g.source, 'g')) || []).map(token => ({name: g.name, token})));
}
