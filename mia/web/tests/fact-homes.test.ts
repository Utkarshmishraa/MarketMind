// T-2507 wave 1 (owner 31 Oct 2026, docs/designs/T-2507-one-job-per-page.md sections 1, 3, 6 and 8): the guard that keeps
// "one home per fact, one computation per fact" true.
//   1. The registry (lib/fact-homes.json) is complete and every computing function exists in its module.
//   2. Placement: following each page's imports (app/<route>/page.* and the System views, through components/, lib/ and
//      hooks/), a page other than a fact's home may not import the fact's computing function or card component, unless it
//      is the home of a fact derived from it (derived_from). Actions are exempt.
//   3. One computation: the copies the shared modules replaced (audit M1-M14) stay deleted.
//   4. No page-local price / rupee / signed / percent / time / age formatter outside the shared modules.
//   5. No KPI strip with more than 6 tiles; no banned word (PCR, OI, ATM, FIFO, p95, CHASE, DECIDE, SHADOW, family, gate) on
//      a KPI label or a card title.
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

// ── wave-2 work list: placements that need a page move (design section 8.2). Each line is the page that still shows the
// fact, with what wave 2 does there. ───────────────────────────────────────────────────────────────────────────────────
export const PENDING_WAVE2: Record<string, Record<string, string>> = {
  'net-today': {
    '/dashboard': 'delete the "My day, net" KPI and its MyDayDetail drawer; at most a link "Trades ›" (8.2 Dashboard)',
    '/orchestrator': 'delete the Desk day-net KPI and its drawer; the Desk gets "Room today" instead (8.1, 8.2 Desk)',
  },
  'cash': {
    '/portfolio': 'delete Cash from the Holdings KPI strip (8.2 Holdings); cash moves to the Desk Size card',
    '/system?view=settings': 'delete the Kite tab "Account facts" cash line; it lives on the Desk Size card (8.1)',
    '/system?view=checks': 'Checks retires; its "Account facts today" block is deleted (8.1 Readiness)',
  },
  'kite-state': {
    '/system?view=checks': 'Checks retires; the Kite check becomes the Health Kite item (8.1 Readiness)',
  },
  'option-walls': {
    '/dashboard': 'delete the "Option chain · all indices" card (section 3)',
  },
  'news-stories': {
    '/dashboard': 'delete the "Market news" card; the KPI links to News (section 3)',
    '/market-insight': 'the research "News" card becomes a link to News with the symbol filter (section 3)',
  },
  'events': {
    '/system?view=checks': 'Checks retires; the calendar check moves to Health (8.1 Readiness)',
  },
  'strategies-register': {
    '/system?view=settings': 'delete the Kite tab "Strategies with results" copy (section 3)',
  },
};

// Card titles and KPI labels with a banned word (section 8.3 renames them in wave 2): page -> the exact texts.
export const PENDING_WORDS: Record<string, string[]> = {
  '/backtesting': ['Idea families', 'Idea families, ranked'],           // 8.3: "Idea types", "Idea types, ranked"
  '/market-insight': ['ATM straddle', 'OI share'],                       // 8.3: "Expected move by expiry"; "OI share" deleted
  '/paper-ledger': ['Your marks by idea family', 'Paper scores by idea family'],   // 8.3: "Idea types" everywhere
};
// KPI strips with more than 6 tiles (section 8.2 sets each page's strip in wave 2): page -> its tile count today.
export const PENDING_KPI_COUNT: Record<string, number> = {};
// Local formatters wave 2 deletes with the card that uses them (file -> names, with the reason in the comment).
// Each is the page module the named wave-2 agent rewrites (design section 7.2); it switches them to lib/ui-core/money.js,
// lib/ist-format.js and lib/ui-core/age.js there. Wave 1 replaced the shared-model copies (dashboard, settings, Checks,
// System, AI, Backtest, Options research and walls, Charts KPIs, Desk Review, stop in force, strategy register).
export const PENDING_FORMATTERS: Record<string, string[]> = {
  // Desk agent: the Desk's CommonJS formatting layer and its cards
  'lib/desk-logic/context-panel.js': ['fmt', 'signed'],
  'lib/desk-logic/desk-day.js': ['rupeesSigned', 'inr'],
  'lib/desk-logic/desk-format-core.js': ['money', 'signedMoney'],
  'lib/desk-logic/desk-format.js': ['pctText'],
  'lib/desk-logic/desk-model.js': ['pctText'],
  'lib/desk-logic/desk-rows.js': ['signedNum', 'ageWords', 'pctOf', 'rupeesLot', 'pct1'],
  'lib/desk-logic/desk-view.js': ['fmtAge', 'fmtRupees', 'fmtPct', 'pct'],
  'lib/desk-logic/desk-watch.js': ['money'],
  'lib/desk-logic/fmt-core.js': ['hhmm'],
  // Trades and Holdings agent
  'lib/personal-trades.js': ['fmtPrice', 'fmtRupees', 'fmtPct', 'fmtTime', 'fmtDateTime', 'pct', 'fmtRate'],
  'components/personal/live-prices.js': ['ageWords'],
  'components/ManualTradeJournal.jsx': ['rupees'],
  'components/portfolio/PortfolioPage.jsx': ['fmt', 'fmtCur'],
  'components/portfolio/holdings-cards.jsx': ['pct'],
  'components/portfolio/holdings-template.jsx': ['pct', 'rupees'],
  'components/StockAnalysisModal.jsx': ['fmt', 'money'],
  'components/StockDecisionPanel.jsx': ['fmtPrice'],
  // Options, Charts and News agent
  'components/market-insight/lib/format.js': ['rupees', 'signed', 'pct', 'fixed'],
  'components/market-insight/Questions.jsx': ['pct'],
  'components/market-insight/model.js': ['fmtAge'],
  'components/chart/model.js': ['fmtPrice'],
  'lib/ask-marketmind.js': ['fmt'],
};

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
  const {healthAreas, healthKpis, healthSummary} = await import('../components/system/health-summary.js');
  const s = healthSummary({now: Date.parse('2026-10-30T10:00:00+05:30')});
  out['/system'] = healthKpis(s, healthAreas(s), true);
  const {servicesKpis} = await import('../components/system/system-screens.js');
  out['/system?view=services'] = servicesKpis({board: null, batch: null});
  const {jobsKpis} = await import('../components/system/jobs-model.js');
  out['/system?view=jobs'] = jobsKpis({health: null, rows: [], next: null});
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
  it('keeps the pending word and KPI lists honest', async () => {
    const strips = await kpiStrips();
    for (const [page, words] of Object.entries(PENDING_WORDS)) {
      const texts = [...(strips[page] || []).map(k => k.label), ...cardTitles(page)];
      for (const w of words) expect(texts, `${page}: ${w}`).toContain(w);
    }
    for (const [page, n] of Object.entries(PENDING_KPI_COUNT)) expect(strips[page]?.length, page).toBe(n);
  });
});
