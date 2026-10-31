// T-2507 wave 1 (owner 31 Oct 2026, docs/designs/T-2507-one-job-per-page.md sections 1, 3, 6 and 8): the guard that keeps
// "one home per fact, one computation per fact" true.
//   1. The registry (lib/fact-homes.json) is complete and every computing function exists in its module.
//   2. Placement: following each page's imports (app/<route>/page.* and the System views, through components/, lib/ and
//      hooks/), a page other than a fact's home may not import the fact's computing function or card component, unless it
//      is the home of a fact derived from it (derived_from). Actions are exempt.
//   3. One computation: the copies the shared modules replaced (audit M1-M14) stay deleted.
//   4. No page-local price / rupee / signed / percent / time / age formatter outside the shared modules.
//   5. No KPI strip with more than 6 tiles; no banned word (PCR, OI, ATM, FIFO, p95, CHASE, DECIDE, SHADOW, family, gate) on
//      a KPI label, a card title or (T-2507 L) a card face's inner labels.
// Wave 2 moves the pages. Until then the known placements and words are listed in PENDING_WAVE2 / PENDING_*: each is an
// `it.fails` case, so the suite turns red the day a page is fixed and its line here is not deleted. Wave-2 agents empty
// these lists; nothing may be added to them without a ticket.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const REG = JSON.parse(fs.readFileSync(path.join(ROOT, 'lib/fact-homes.json'), 'utf8'));
const rel = (abs: string) => path.relative(ROOT, abs).split(path.sep).join('/');
const read = (file: string) => fs.readFileSync(path.join(ROOT, file), 'utf8');

type Fact = {id: string; kind: 'fact' | 'action'; name: string; home: {page: string; card: string}; module: string | null;
  function: string | null; also?: string[]; component?: string; derived_from?: string[]; allowed_links: string[]; planned?: string};
const FACTS: Fact[] = REG.facts;
const PAGES: Record<string, string> = REG.pages;

// ── wave-2 work list (design section 8.2): one file per wave-2 agent in tests/fact-homes-pending/ (a: Dashboard and
// Backtest, b: Desk, c: Trades, d: Options/Charts/News, e: System and header), so no two agents edit one file. Each file
// holds `wave2` (fact -> page -> what wave 2 does there), `words` (page -> card/KPI texts with a banned word),
// `kpi_count` (page -> tile count over 6) and `formatters` (file -> local formatter names). Every entry is an `it.fails`
// case: the suite turns red the day a page is fixed and its line is not deleted. Nothing may be added without a ticket;
// when every file is empty the folder is deleted.
type Pending = {wave2: Record<string, Record<string, string>>; words: Record<string, string[]>;
  kpi_count: Record<string, number>; formatters: Record<string, string[]>};
const PENDING_DIR = path.join(ROOT, 'tests/fact-homes-pending');
const PENDING: Pending[] = fs.existsSync(PENDING_DIR)
  ? fs.readdirSync(PENDING_DIR).filter(f => f.endsWith('.json')).sort()
    .map(f => JSON.parse(fs.readFileSync(path.join(PENDING_DIR, f), 'utf8')) as Pending)
  : [];
const merge = <T>(pick: (p: Pending) => Record<string, T>, join: (a: T, b: T) => T) => PENDING.reduce((out, p) => {
  for (const [k, v] of Object.entries(pick(p) || {})) out[k] = k in out ? join(out[k], v) : v;
  return out;
}, {} as Record<string, T>);
export const PENDING_WAVE2 = merge(p => p.wave2, (a, b) => ({...a, ...b}));
export const PENDING_WORDS = merge(p => p.words, (a, b) => [...a, ...b]);
export const PENDING_KPI_COUNT = merge(p => p.kpi_count, (_a, b) => b);
export const PENDING_FORMATTERS = merge(p => p.formatters, (a, b) => [...a, ...b]);

// ── import graph ─────────────────────────────────────────────────────────────────────────────────────────────────────
const EXTS = ['', '.js', '.jsx', '.ts', '.tsx', '.cjs', '.mjs', '.json', '/index.js', '/index.ts', '/index.tsx', '/index.jsx'];
const SOURCE = /\.(jsx?|tsx?|cjs|mjs)$/;

function stripComments(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|[^:'"`\w])\/\/.*$/gm, '$1');
}
function resolveSpec(fromAbs: string, spec: string): string | null {
  let base: string;
  if (spec.startsWith('@/')) base = path.join(ROOT, spec.slice(2));
  else if (spec.startsWith('.')) base = path.resolve(path.dirname(fromAbs), spec);
  else return null;
  for (const e of EXTS) {
    const p = base + e;
    if (fs.existsSync(p) && fs.statSync(p).isFile()) return p;
  }
  return null;
}

type Binding = {module: string; names: Set<string>; ns: string[]; locals: Map<string, string>; spec: string; kind: 'static' | 'dynamic' | 'side'};
type FileInfo = {deps: string[]; bindings: Binding[]; body: string; reexports: string[]};
const CACHE = new Map<string, FileInfo>();

function parse(abs: string): FileInfo {
  const hit = CACHE.get(abs);
  if (hit) return hit;
  const raw = SOURCE.test(abs) ? fs.readFileSync(abs, 'utf8') : '';
  const src = stripComments(raw);
  const bindings: Binding[] = [];
  const reexports: string[] = [];
  const deps = new Set<string>();
  const add = (spec: string, names: string[] = [], ns: string[] = [], locals = new Map<string, string>(), kind: Binding['kind'] = 'static') => {
    const r = resolveSpec(abs, spec);
    if (!r || r.includes(`${path.sep}node_modules${path.sep}`)) return null;
    deps.add(r);
    bindings.push({module: r, names: new Set(names), ns, locals, spec, kind});
    return r;
  };
  const clauseNames = (clause: string) => {
    const names: string[] = [], ns: string[] = [];
    const locals = new Map<string, string>();
    const braces = /\{([^}]*)\}/.exec(clause);
    if (braces) for (const part of braces[1].split(',')) {
      const [name, local] = part.trim().replace(/^type\s+/, '').split(/\s+as\s+|\s*:\s*/).map(x => x.trim());
      if (name) { names.push(name); locals.set(local || name, name); }
    }
    const star = /\*\s+as\s+([\w$]+)/.exec(clause);
    if (star) ns.push(star[1]);
    const def = /^\s*(?:type\s+)?([\w$]+)\s*(?:,|$)/.exec(clause.replace(/\{[^}]*\}/, ''));
    if (def && def[1] !== 'type') ns.push(def[1]);
    return {names, ns, locals};
  };
  for (const m of src.matchAll(/\bimport\s+([\w$*{}\s,]+?)\s+from\s+['"]([^'"]+)['"]/g)) {
    const {names, ns, locals} = clauseNames(m[1]);
    add(m[2], names, ns, locals);
  }
  for (const m of src.matchAll(/\bexport\s+([\w$*{}\s,]+?)\s+from\s+['"]([^'"]+)['"]/g)) {
    const {names} = clauseNames(m[1]);
    const r = add(m[2], names);
    if (r) reexports.push(r);
  }
  for (const m of src.matchAll(/\bimport\s+['"]([^'"]+)['"]/g)) add(m[1], [], [], new Map(), 'side');
  for (const m of src.matchAll(/\bimport\(\s*['"]([^'"]+)['"]\s*\)/g)) add(m[1], [], [], new Map(), 'dynamic');
  for (const m of src.matchAll(/(?:const|let|var)\s+(\{[^}]*\}|[\w$]+)\s*=\s*require\(\s*['"]([^'"]+)['"]\s*\)/g)) {
    const lhs = m[1];
    if (lhs.startsWith('{')) { const c = clauseNames(lhs); add(m[2], c.names, [], c.locals); }
    else add(m[2], [], [lhs]);
  }
  for (const m of src.matchAll(/require\(\s*['"]([^'"]+)['"]\s*\)(?:\.([\w$]+))?/g)) add(m[1], m[2] ? [m[2]] : []);
  // CJS aggregation: `module.exports = {...R}` re-exports what R = require(...) holds
  for (const m of src.matchAll(/\.\.\.([\w$]+)/g)) {
    const b = bindings.find(x => x.ns.includes(m[1]));
    if (b && /module\.exports/.test(src)) reexports.push(b.module);
  }
  const info = {deps: [...deps], bindings, body: src, reexports};
  CACHE.set(abs, info);
  return info;
}

const REACH = new Map<string, Set<string>>();
function reachable(entry: string): Set<string> {
  const hit = REACH.get(entry);
  if (hit) return hit;
  const seen = new Set<string>();
  const stack = [path.join(ROOT, entry)];
  while (stack.length) {
    const f = stack.pop() as string;
    if (seen.has(f)) continue;
    seen.add(f);
    for (const d of parse(f).deps) if (!seen.has(d)) stack.push(d);
  }
  REACH.set(entry, seen);
  return seen;
}

// ── name-level walk: a page uses a module's export only when code it runs refers to it ─────────────────────────────────
// A file is split into its top-level declarations; from the names a page asks of it, the walk keeps the declarations
// those names reach inside the file (a closure over identifiers) and follows only the imports that code refers to. So a
// page that imports one helper of a shared model does not "use" every fact the model's other functions compute. A file
// with no top-level declarations (the Desk's CommonJS factories) counts as wholly used.
type Decl = {names: string[]; body: string};
const DECLS = new Map<string, {decls: Decl[]; preamble: string} | null>();
const DECL_START = /^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?\s+([\w$]+)|(?:const|let|var|class)\s+(\{[^=]*\}|[\w$]+))/;
function declsOf(abs: string) {
  if (DECLS.has(abs)) return DECLS.get(abs) ?? null;
  const lines = parse(abs).body.split('\n');
  const decls: Decl[] = [];
  let pre = '', cur: Decl | null = null;
  for (const line of lines) {
    const m = DECL_START.exec(line);
    const exportDefault = /^export\s+default\s+([\w$]+)\s*;?\s*$/.exec(line);
    const exportList = /^export\s*\{([^}]*)\}\s*;?\s*$/.exec(line);
    if (m || exportDefault || exportList) {
      if (cur) decls.push(cur);
      const names: string[] = [];
      if (m?.[1]) names.push(m[1]);
      if (m?.[2]) names.push(...m[2].replace(/[{}]/g, '').split(',').map(s => s.split(':').pop()!.trim()).filter(Boolean));
      if (/^export\s+default\b/.test(line)) names.push('default');
      if (exportList) for (const part of exportList[1].split(',')) { const [a, b] = part.trim().split(/\s+as\s+/); if (a) names.push((b || a).trim()); }
      cur = {names, body: line};
    } else if (cur && !/^(import|export\s+[\w$*{}\s,]+\s+from)\b/.test(line)) {
      cur.body += `\n${line}`;
    } else if (!/^(import|export\s+[\w$*{}\s,]+\s+from)\b/.test(line)) pre += `\n${line}`;
  }
  if (cur) decls.push(cur);
  const out = decls.length ? {decls, preamble: pre} : null;
  DECLS.set(abs, out);
  return out;
}
const IDENT = /[A-Za-z_$][\w$]*/g;
/** The code of `abs` that the names `want` reach ('ALL' = the whole file). */
function usedCode(abs: string, want: Set<string> | 'ALL'): string {
  const d = declsOf(abs);
  if (want === 'ALL' || !d) return parse(abs).body;
  const seen = new Set<Decl>();
  let text = d.preamble;
  let frontier = new Set(want);
  while (frontier.size) {
    const next = new Set<string>();
    for (const decl of d.decls) {
      if (seen.has(decl) || !decl.names.some(n => frontier.has(n))) continue;
      seen.add(decl);
      text += `\n${decl.body}`;
      for (const id of decl.body.match(IDENT) || []) next.add(id);
    }
    frontier = next;
  }
  return text;
}

const USES = new Map<string, Map<string, Set<string> | 'ALL'>>();
/** Every module a page runs, with the export names it uses of each ('ALL' = the module as a whole). */
function pageUses(entry: string): Map<string, Set<string> | 'ALL'> {
  const hit = USES.get(entry);
  if (hit) return hit;
  const visited = new Map<string, Set<string> | 'ALL'>();
  const queue: Array<[string, Set<string> | 'ALL']> = [[path.join(ROOT, entry), 'ALL']];
  // an action (a login, a loader, the quick chart) is one component that opens from any page: its own code belongs to it
  const actions = new Set(FACTS.filter(f => f.kind === 'action' && f.component).map(f => path.join(ROOT, f.component as string)));
  const merge = (file: string, names: Set<string> | 'ALL') => {
    const had = visited.get(file);
    if (had === 'ALL') return false;
    if (names === 'ALL') { visited.set(file, 'ALL'); return true; }
    const set = new Set(had || []);
    const before = set.size;
    for (const n of names) set.add(n);
    if (had && set.size === before) return false;
    visited.set(file, set);
    return true;
  };
  while (queue.length) {
    const [file, want] = queue.shift()!;
    if (!merge(file, want) || (actions.has(file) && file !== path.join(ROOT, entry))) continue;
    const info = parse(file);
    const code = usedCode(file, visited.get(file)!);
    const ids = new Set(code.match(IDENT) || []);
    for (const b of info.bindings) {
      const names = new Set<string>();
      let all = false;
      for (const [local, imported] of b.locals) if (ids.has(local)) names.add(imported);
      for (const n of b.names) if (!b.locals.has(n) && [...b.locals.values()].every(v => v !== n) && ids.has(n)) names.add(n);
      for (const ns of b.ns) {
        if (!ids.has(ns)) continue;
        const dotted = [...code.matchAll(new RegExp(`\\b${ns}\\s*\\.\\s*([\\w$]+)`, 'g'))].map(m => m[1]);
        const bare = new RegExp(`\\b${ns}\\b(?!\\s*\\.)`).test(code.replace(new RegExp(`(?:import|const|let|var)\\s+[^\\n]*\\b${ns}\\b[^\\n]*`, 'g'), ''));
        if (bare) all = true;
        dotted.forEach(x => names.add(x));
      }
      const reexported = info.reexports.includes(b.module) && (want === 'ALL' || [...b.names].some(n => (want as Set<string>).has(n)));
      if (b.kind === 'side' || (b.kind === 'dynamic' && code.includes(b.spec))) all = true;
      if (reexported) { if (want === 'ALL') all = true; else for (const n of want) names.add(n); }
      if (all) queue.push([b.module, 'ALL']);
      else if (names.size) queue.push([b.module, names]);
    }
  }
  USES.set(entry, visited);
  return visited;
}

/** The pages (registry keys) whose code uses the fact's computing function(s) or its card component. */
function pagesUsing(fact: Fact): string[] {
  const out: string[] = [];
  const modAbs = fact.module ? path.join(ROOT, fact.module) : null;
  const names = [fact.function, ...(fact.also || [])].filter(Boolean) as string[];
  const compAbs = fact.component ? path.join(ROOT, fact.component) : null;
  for (const [page, entry] of Object.entries(PAGES)) {
    const uses = pageUses(entry);
    const got = modAbs ? uses.get(modAbs) : undefined;
    const byFunction = Boolean(got) && names.length > 0 && (got === 'ALL' || names.some(n => (got as Set<string>).has(n)));
    if (byFunction || (compAbs && uses.has(compAbs))) out.push(page);
  }
  return out;
}

/** Pages that may compute the fact: its home and the homes of the facts derived from it. */
function legalPages(fact: Fact): Set<string> {
  const ok = new Set([fact.home.page]);
  for (const g of FACTS) if ((g.derived_from || []).includes(fact.id)) ok.add(g.home.page);
  return ok;
}

// ── 1. registry ──────────────────────────────────────────────────────────────────────────────────────────────────────
describe('fact registry (lib/fact-homes.json)', () => {
  it('names an existing entry file for every page', () => {
    for (const [page, entry] of Object.entries(PAGES)) expect(fs.existsSync(path.join(ROOT, entry)), `${page}: ${entry}`).toBe(true);
  });
  it('gives every fact one id, a kind, a home page and its links', () => {
    const ids = FACTS.map(f => f.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const f of FACTS) {
      expect(['fact', 'action'], f.id).toContain(f.kind);
      expect(Object.keys(PAGES), `${f.id} home`).toContain(f.home.page);
      expect(f.home.card, `${f.id} card`).toBeTruthy();
      expect(Array.isArray(f.allowed_links), `${f.id} allowed_links`).toBe(true);
      for (const p of f.allowed_links) expect(Object.keys(PAGES), `${f.id} link ${p}`).toContain(p);
      for (const d of f.derived_from || []) expect(ids, `${f.id} derived_from ${d}`).toContain(d);
      expect(f.allowed_links, `${f.id}: the home is not a link`).not.toContain(f.home.page);
    }
  });
  it('covers every fact of design sections 3 and 8.1', () => {
    const must = ['index-price', 'index-day', 'session-state', 'kite-state', 'data-freshness', 'open-risk', 'trade-risk', 'net-today',
      'room-today', 'cash', 'ideas-ready', 'idea-levels', 'trade-levels', 'open-alerts', 'alert-history', 'option-walls', 'news-stories',
      'nifty-plan', 'against-plan', 'events', 'sectors-movers', 'backtest-families', 'past-results', 'strategies-register', 'services',
      'jobs', 'ban-list-load', 'storage', 'ai-state', 'evening-notes', 'readiness', 'previous-day-range', 'chart-high-low', 'idea-outcomes',
      'paper-results', 'strike-context', 'kite-login', 'service-restart'];
    expect(FACTS.map(f => f.id)).toEqual(expect.arrayContaining(must));
  });
  it('points every computed fact at a function its module defines', () => {
    for (const f of FACTS) {
      if (!f.module) { expect(f.function, `${f.id}: no module, no function`).toBeNull(); continue; }
      expect(fs.existsSync(path.join(ROOT, f.module)), `${f.id}: ${f.module}`).toBe(true);
      const src = read(f.module);
      for (const n of [f.function, ...(f.also || [])].filter(Boolean) as string[]) {
        expect(new RegExp(`(function\\s+${n}\\b|(const|let)\\s+${n}\\s*=|export\\s*\\{[^}]*\\b${n}\\b)`).test(src), `${f.id}: ${f.module} defines ${n}`).toBe(true);
      }
      if (f.component) expect(fs.existsSync(path.join(ROOT, f.component)), `${f.id}: ${f.component}`).toBe(true);
    }
  });
});

// ── 2. placement ─────────────────────────────────────────────────────────────────────────────────────────────────────
describe('one home per fact: pages other than the home only link', () => {
  for (const f of FACTS.filter(x => x.kind === 'fact' && x.module)) {
    const pending = PENDING_WAVE2[f.id] || {};
    it(`${f.id} is computed only on ${f.home.page}${(f.derived_from || []).length ? ' and its derived homes' : ''}`, () => {
      const legal = legalPages(f);
      const offenders = pagesUsing(f).filter(p => !legal.has(p) && !(p in pending));
      expect(offenders, `${f.name}: home ${f.home.page} > ${f.home.card}`).toEqual([]);
    });
    for (const [page, why] of Object.entries(pending)) {
      it.fails(`wave 2: ${f.id} still on ${page} (${why})`, () => {
        expect(pagesUsing(f)).not.toContain(page);
      });
    }
  }
  it('lists pending placements only for guarded facts', () => {
    const guarded = new Set(FACTS.filter(x => x.kind === 'fact' && x.module).map(x => x.id));
    for (const id of Object.keys(PENDING_WAVE2)) expect(guarded.has(id), id).toBe(true);
  });
});

// ── 3. one computation: the replaced copies stay deleted ────────────────────────────────────────────────────────────
// [file, function] pairs the shared modules replaced (audit 31 Oct section 6, M1-M14). A file that no longer exists passes.
export const RETIRED_COPIES: Array<[string, string, string]> = [
  ['components/dashboard/schedule.js', 'phaseAt', 'M2: lib/session-phase.js phaseAt'],
  ['components/shell/model.js', 'shellPhase', 'M2: lib/session-phase.js shellPhase'],
  ['components/settings/model.js', 'phaseFor', 'M2: lib/session-phase.js phaseOf'],
  ['lib/kite-token.js', 'KITE_TOKEN', 'M1: lib/kite-state.js KITE_TOKEN (one Kite docs fact)'],
  ['components/settings/model.js', 'kiteState', 'M1: lib/kite-state.js kiteState; the Kite tab view is kiteTabView'],
  ['components/settings/model.js', 'sessionValidUntil', 'M1: lib/kite-state.js kiteValidUntil'],
  ['components/settings/model.js', 'KITE_DOC', 'M1: lib/kite-state.js KITE_TOKEN'],
  ['lib/journal-view.js', 'kiteView', 'M1: renamed kiteTodayView (an unrelated name clash)'],
  ['components/dashboard/schedule.js', 'addDays', 'M3: lib/market-calendar.js addDays'],
  ['components/market-insight/model.js', 'addDays', 'M3: lib/market-calendar.js addDays'],
  ['components/session/model.js', 'addDays', 'M3: lib/market-calendar.js addDays'],
  ['components/session/model.js', 'tradingDaysTo', 'M3: lib/market-calendar.js tradingSessions'],
  ['lib/desk-logic/desk-day.js', 'tradingDaysBetween', 'M3: lib/market-calendar.js tradingSessions'],
  ['lib/desk-logic/desk-format.js', 'servedSession', 'M3: lib/market-calendar.js sessionStep'],
  ['lib/desk-logic/desk-format.js', 'dayAddIso', 'M3: lib/market-calendar.js addDays'],
  ['lib/desk-logic/desk-format.js', 'servedDayState', 'M3: lib/market-calendar.js dayState'],
  ['lib/desk-logic/desk-rows.js', 'dayLabel', 'M3: lib/market-calendar.js dayLabel'],
  ['components/market-insight/model.js', 'dayLabel', 'M3: lib/market-calendar.js dayLabel'],
  ['components/market-insight/model.js', 'tradingSessions', 'M3: lib/market-calendar.js tradingSessions'],
  ['components/market-insight/model.js', 'previousTradingDay', 'M3: lib/market-calendar.js previousSessionDay (an alias)'],
  ['components/market-insight/model.js', 'isTradingDay', 'M3: dead (no caller); the calendar answers isTradingDay through dayState'],
  ['components/market-insight/model.js', 'expiryInfo', 'M3: lib/market-calendar.js expiryInfo'],
  ['components/market-insight/model.js', 'frozenInfo', 'M4: lib/session-phase.js closingAuctionNote'],
  ['components/dashboard/model.js', 'freezeNote', 'M4: lib/session-phase.js closingAuctionNote'],
  ['components/dashboard/model.js', 'gapFor', 'M13: lib/market-day.js gapFor'],
  ['components/dashboard/model.js', 'breadthView', 'M13: lib/market-day.js breadthView'],
  ['components/dashboard/model.js', 'fromOpen', 'M13: lib/market-day.js fromOpen'],
  ['components/chart/chart-kpis.js', 'sessionOf', 'M13: lib/market-day.js candleSession'],
  ['components/chart/LiveChartView.jsx', 'sessionFacts', 'M13: lib/market-day.js candleSession'],
  ['lib/desk-logic/desk-rows.js', 'positionLevels', 'M7: lib/position-levels.js positionLevels'],
  ['lib/item-levels.js', 'levelsOfItem', 'M7: lib/position-levels.js levelsOfItem'],
  ['components/market-insight/model.js', 'wallsSummary', 'M9: lib/option-context.js wallsSummary on chainWalls'],
  ['components/dashboard/template.js', 'mySymbols', 'M10: lib/story-match.js'],
  ['components/dashboard/template.js', 'tickersOf', 'M10: lib/story-match.js storySymbols'],
  ['components/portfolio/holdings-view.js', 'newsBySymbol', 'M10: lib/story-match.js storiesAbout'],
  ['components/system/model.js', 'jobRow', 'M11: components/system/jobs-model.js jobRows'],
  ['components/system/model.js', 'afterCloseChainView', 'M11: components/system/jobs-model.js'],
  ['components/system/model.js', 'overviewView', 'M11: dead (no caller)'],
  ['components/system/system-screens.js', 'jobsCard', 'T-2507: the Services "Nightly jobs" card; the jobs are jobs-model.js jobRows'],
  ['components/system/system-screens.js', 'servicesKpis', 'T-2507: Nightly jobs, Incidents today, Kite API use and Data tiles deleted; Overall is overallKpi'],
  ['components/shell/system-health.js', 'systemHealthLine', 'T-2507: the System pill; the Ready chip is lib/readiness.js headerReadiness'],
  ['components/shell/model.js', 'kiteView', 'T-2507: the Kite chip is market-panel.js kiteChip; the quote age is lib/data-freshness.js'],
  ['components/shell/market-panel.js', 'statusView', 'T-2507: lib/data-freshness.js dataFreshness (prices and capture) and kiteChip'],
  ['components/settings/model.js', 'liveCashLine', 'T-2507 8.1: cash is the Desk Size card\'s (lib/account-cash.js)'],
  ['components/settings/model.js', 'baseLine', 'T-2507 8.1: cash is the Desk Size card\'s (lib/account-cash.js)'],
  ['components/settings/model.js', 'keyRows', 'T-2507: one Every setting list (components/system/model.js settingsGroups)'],
  ['lib/batch-health.js', 'banListHint', 'M12: lib/ban-list.js banListState'],
  ['lib/desk-logic/desk-model.js', 'dayLine', 'M6: renamed deskDayLine (two different functions had one name)'],
  ['components/dashboard/model.js', 'signedPct', 'M5: lib/ui-core/money.js moveText'],
  ['components/dashboard/model.js', 'signedPts', 'M5: lib/ui-core/money.js signedNumber'],
  ['components/dashboard/model.js', 'rupees', 'M5: lib/ui-core/money.js exactMoney'],
  ['components/dashboard/template.js', 'moveText', 'M5: lib/ui-core/money.js moveText (an alias)'],
  ['components/chart/chart-kpis.js', 'rupees', 'M5: lib/ui-core/money.js sentenceMoney (it used a hyphen for a loss)'],
  ['components/market-insight/research-model.js', 'signed', 'M5: lib/ui-core/money.js signedNumber'],
  ['lib/desk-logic/desk-review.js', 'r2', 'M5: lib/ui-core/money.js'],
  ['lib/desk-logic/desk-review.js', 'sgn', 'M5: lib/ui-core/money.js signedNumber'],
  ['lib/desk-logic/desk-review.js', 'fix', 'M5: lib/ui-core/money.js exactMoney'],
];
const defines = (src: string, name: string) => new RegExp(`(function\\s+${name}\\s*\\(|(const|let|var)\\s+${name}\\s*=|export\\s*\\{[^}]*\\b${name}\\b)`).test(stripComments(src));

describe('one computation per fact: replaced copies stay deleted', () => {
  for (const [file, name, why] of RETIRED_COPIES) {
    it(`${file} no longer defines ${name} (${why})`, () => {
      const abs = path.join(ROOT, file);
      expect(fs.existsSync(abs) && defines(fs.readFileSync(abs, 'utf8'), name)).toBe(false);
    });
  }
});

// ── 4. shared formatters only ────────────────────────────────────────────────────────────────────────────────────────
const SHARED_FORMATTERS = new Set(['lib/ui-core/money.js', 'lib/ui-core/age.js', 'lib/ist-format.js', 'lib/r-format.js']);
const FORMATTER_NAMES = '(?:fmt|fmtPrice|fmtCur|fmtRupees|fmtPct|fmtPercent|fmtAge|fmtTime|fmtDateTime|fmtIst|fmtRate|rupees|rupee|rupeesSigned|rupeesLot|inr|pct|pct1|pctText|pctOf|percent|signed|signedPct|signedPts|signedRupees|signedNum|signedMoney|sgn|fix|fixed|r2|money|moneyText|timeText|hhmm|ageWords)';
const FORMATTER_DEF = new RegExp(`^\\s*(?:export\\s+)?(?:function\\s+(${FORMATTER_NAMES})\\s*\\(|(?:const|let)\\s+(${FORMATTER_NAMES})\\s*=\\s*(?:\\([^)]*\\)|[\\w$]+)\\s*(?::\\s*[\\w$<>|\\s]+)?=>)`, 'gm');

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, {withFileTypes: true})) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (SOURCE.test(e.name)) out.push(p);
  }
  return out;
}
export function localFormatters(): Record<string, string[]> {
  const found: Record<string, string[]> = {};
  for (const abs of [...walk(path.join(ROOT, 'components')), ...walk(path.join(ROOT, 'lib'))]) {
    const file = rel(abs);
    if (SHARED_FORMATTERS.has(file) || file.startsWith('lib/ui-core/')) continue;   // the shared core (ui-core) is the home
    const names = [...stripComments(fs.readFileSync(abs, 'utf8')).matchAll(FORMATTER_DEF)].map(m => m[1] || m[2]);
    if (names.length) found[file] = [...new Set(names)];
  }
  return found;
}

describe('shared formatters only (lib/ui-core/money.js, lib/ist-format.js, lib/ui-core/age.js)', () => {
  it('finds no page-local price, rupee, signed, percent, time or age formatter', () => {
    const found = localFormatters();
    const left = Object.fromEntries(Object.entries(found)
      .map(([f, names]) => [f, names.filter(n => !(PENDING_FORMATTERS[f] || []).includes(n))] as const).filter(([, n]) => n.length));
    expect(left).toEqual({});
  });
  it('keeps the pending formatter list honest (each still exists)', () => {
    const found = localFormatters();
    for (const [f, names] of Object.entries(PENDING_FORMATTERS)) for (const n of names) expect(found[f] || [], `${f} ${n}`).toContain(n);
  });
});

// ── 5. KPI strips and card faces ────────────────────────────────────────────────────────────────────────────────────
export const BANNED = /\b(PCR|OI|ATM|FIFO|p95|CHASE|DECIDE|SHADOW)\b|\bfamil(y|ies)\b|\bgates?\b/i;
const BANNED_CASED = (text: string) => {
  const m = BANNED.exec(text);
  if (!m) return false;
  return m[1] ? /^(PCR|OI|ATM|FIFO|p95|CHASE|DECIDE|SHADOW)$/.test(m[1]) : true;
};

/** Each page's KPI strip as its builder returns it for an empty read (the strip always shows every tile). */
async function kpiStrips(): Promise<Record<string, Array<{label: string}>>> {
  const out: Record<string, Array<{label: string}>> = {};
  const {dashboardKpis} = await import('../components/dashboard/template.js');
  out['/dashboard'] = dashboardKpis({});
  const {deskKpis} = await import('../components/desk/desk-kpis.js');
  out['/orchestrator'] = deskKpis({lanes: []}, {}, Date.parse('2026-10-30T10:00:00+05:30'));
  const {tradesKpis} = await import('../components/personal/trades-kpis.jsx');
  out['/personal-trades'] = tradesKpis({day: null, strip: null, lanes: null, ctx: {}, riskDay: null, loading: true});
  const {holdingsKpis} = await import('../components/portfolio/holdings-template.jsx');
  out['/portfolio'] = holdingsKpis({});
  const {optionsKpis} = await import('../components/market-insight/options-model.js');
  out['/market-insight'] = optionsKpis({symbol: 'NIFTY', oiQuery: {}});
  const {chartKpis} = await import('../components/chart/chart-kpis.js');
  out['/chart'] = chartKpis({d: {}, view: {}, staleSeconds: 60});
  const {familyKpis} = await import('../components/backtesting/backtest-screens.js');
  out['/backtesting'] = familyKpis({families: null});
  const {paperKpis} = await import('../components/paper-ledger/paper-board.js');
  out['/paper-ledger'] = paperKpis({live: null, replay: null, outside: null});
  const {healthKpis, healthSummary} = await import('../components/system/health-summary.js');
  out['/system'] = healthKpis(healthSummary({now: Date.parse('2026-10-30T10:00:00+05:30')}), true);
  const {kiteAccountsKpis} = await import('../components/system/kite-accounts-model.js');
  out['/system?view=kite'] = kiteAccountsKpis({state: null, usage: undefined, accounts: undefined});
  const {overallKpi} = await import('../components/system/system-screens.js');
  const {jobsKpis} = await import('../components/system/jobs-model.js');
  out['/system?view=services'] = [overallKpi({board: null}), ...jobsKpis({health: null, rows: [], next: null})];
  const {storageKpis} = await import('../components/system/storage-model.js');
  out['/system?view=storage'] = storageKpis(null);
  const {systemAiKpis} = await import('../components/ai/ai-screens.ts');
  out['/system?tab=ai'] = systemAiKpis(null);
  return out;
}

const CARD_TITLE = [
  /<(?:Card|Section|FoldHead)\b[^>]*?\btitle=(?:"([^"]+)"|\{'([^']+)'\}|\{"([^"]+)"\}|\{`([^`$]+)`\})/g,
  /\{\s*id:\s*['"][\w-]+['"],\s*title:\s*(?:'([^']+)'|"([^"]+)"|`([^`$]+)`)/g,
];
/** Literal card titles in the files a page reaches (drawer files excluded: a drawer may explain the terms). */
function cardTitles(page: string): string[] {
  const out = new Set<string>();
  for (const abs of reachable(PAGES[page])) {
    const file = rel(abs);
    if (!file.startsWith('components/') || /Drawer|drawerTiles|teaching|glossary/i.test(file)) continue;
    const src = stripComments(fs.readFileSync(abs, 'utf8'));
    for (const re of CARD_TITLE) for (const m of src.matchAll(re)) {
      const t = m.slice(1).find(Boolean);
      if (t) out.add(t);
    }
  }
  return [...out];
}

// T-2507 L (owner 31 Oct, Options: "PUT OI MAX", "PCR (OI) BY WINDOW", "ΔOI BY STRIKE", "ATM" on the card faces while the
// titles were clean): the inner labels of a card face are checked too. Two readers:
//  - every page: the literal label text in the files it reaches (a term / column / caption / heading / summary / form
//    label, and a fact row's `label:` beside its `value:`), drawer files excluded as for the titles;
//  - Options (its question views draw both the card face and the drawer from one file): the face itself, rendered from the
//    fixture payloads (each card's body and footer, never its drawer), and the label elements read from that markup.
const FACE_LABEL = [
  /<(?:dt|th|caption|summary|legend|h[1-6]|label)\b[^>]*>([^<>{}]*[A-Za-z][^<>{}]*)</g,
  /\{\s*label:\s*(?:'([^']+)'|"([^"]+)"|`([^`$]+)`)\s*,\s*value:/g,
];
const RENDERED_FACES = new Set(['components/market-insight/']);
/** Literal inner labels of the card faces in the files a page reaches (drawer files and rendered faces excluded). */
export function faceLabels(page: string): Array<{text: string; at: string}> {
  const out: Array<{text: string; at: string}> = [];
  for (const abs of reachable(PAGES[page])) {
    const file = rel(abs);
    if (!file.startsWith('components/') || /Drawer|drawerTiles|teaching|glossary/i.test(file)) continue;
    if ([...RENDERED_FACES].some(dir => file.startsWith(dir))) continue;
    const src = stripComments(fs.readFileSync(abs, 'utf8'));
    for (const re of FACE_LABEL) for (const m of src.matchAll(re)) {
      const t = m.slice(1).find(Boolean)?.trim();
      if (t) out.push({text: t, at: `${file}:${src.slice(0, m.index).split('\n').length}`});
    }
  }
  return out;
}

/** The Options cards' faces as drawn from the fixture payloads: the text of every label element (no drawer). */
export async function optionsFaceLabels(): Promise<string[]> {
  const React = await import('react');
  const {renderWithQuery} = await import('./support/render-query');
  const {optionsScreen} = await import('../components/market-insight/InsightScreen.jsx');
  const {FIXTURE_RENDERERS, SCREEN_DATA} = await import('./market-insight-screen-fixtures.jsx');
  const F = await import('./market-insight-fixtures.js');
  const noop = () => {};
  const {cards} = optionsScreen({symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
    ui: {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false}, now: F.NOW, actions: new Proxy({}, {get: () => noop}),
    renderers: FIXTURE_RENDERERS, data: SCREEN_DATA, staleAfter: F.CONTEXT_CONFIG.stale_after_seconds, placed: true});
  const labels: string[] = [];
  for (const c of cards) {
    const html = renderWithQuery(React.createElement(React.Fragment, null, c.body, c.footer || null));
    for (const m of html.matchAll(/<(dt|th|caption|summary|legend|h[1-6]|label|button)\b[^>]*>([\s\S]*?)<\/\1>/g)) {
      const t = m[2].replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
      if (t) labels.push(t);
    }
  }
  return labels;
}

describe('clear at a glance: KPI strips and card faces', () => {
  it('has no KPI strip with more than 6 tiles', async () => {
    const strips = await kpiStrips();
    const over = Object.fromEntries(Object.entries(strips).filter(([p, k]) => k.length > 6 && PENDING_KPI_COUNT[p] !== k.length).map(([p, k]) => [p, k.length]));
    expect(over).toEqual({});
  });
  it('has no banned word on a KPI label or a card title', async () => {
    const strips = await kpiStrips();
    const bad: Record<string, string[]> = {};
    for (const page of Object.keys(PAGES)) {
      const texts = [...(strips[page] || []).map(k => k.label), ...cardTitles(page)];
      const hits = texts.filter(t => BANNED_CASED(String(t)) && !(PENDING_WORDS[page] || []).includes(String(t)));
      if (hits.length) bad[page] = hits;
    }
    expect(bad).toEqual({});
  });
  it('has no banned word on a card face\'s inner labels (terms, columns, captions, headings, fact rows)', () => {
    const bad: Record<string, string[]> = {};
    // the reader finds the labels it guards (a pattern change cannot empty this check)
    expect(Object.keys(PAGES).reduce((n, page) => n + faceLabels(page).length, 0)).toBeGreaterThan(20);
    for (const page of Object.keys(PAGES)) {
      const hits = faceLabels(page).filter(l => BANNED_CASED(l.text) && !(PENDING_WORDS[page] || []).includes(l.text));
      if (hits.length) bad[page] = [...new Set(hits.map(l => `${l.text} (${l.at})`))];
    }
    expect(bad).toEqual({});
  });
  it('Options: no banned word on the drawn card faces (the drawers may explain the terms)', async () => {
    const labels = await optionsFaceLabels();
    expect(labels.length).toBeGreaterThan(5);   // the faces were drawn (a fixture change cannot empty this check)
    expect(labels.filter(t => BANNED_CASED(t))).toEqual([]);
  });
  it('keeps the pending word and KPI lists honest', async () => {
    const strips = await kpiStrips();
    for (const [page, words] of Object.entries(PENDING_WORDS)) {
      const texts = [...(strips[page] || []).map(k => k.label), ...cardTitles(page), ...faceLabels(page).map(l => l.text)];
      for (const w of words) expect(texts, `${page}: ${w}`).toContain(w);
    }
    for (const [page, n] of Object.entries(PENDING_KPI_COUNT)) expect(strips[page]?.length, page).toBe(n);
  });
});
