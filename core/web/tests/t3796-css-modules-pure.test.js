// T-3796 (17 Nov 2026 06:44: the release gate passed, then the deploy's web image build failed on
// `Selector "[data-atm='true'] > td" is not pure` in components/market-insight/InsightScreen.module.css and the app
// rolled back): every CSS module of the client keeps to the "pure" mode next build compiles CSS modules with
// (next/dist/build/webpack/config/blocks/css/loaders/modules.js: css-loader modules.mode 'pure', which runs
// postcss-modules-local-by-default). The rule: each comma-separated selector holds at least one local class or id
// (outside :global(...)); a selector made only of tags, attributes and global classes fails the build.
// The checker below is a small tokenizer of its own (core/web declares no CSS parser): comments, strings, nested
// at-rules (@media, @supports, @container, @layer), @keyframes steps (from / to / 50% are not selectors), ICSS
// :export / :import blocks, :is / :where / :not / :has groups, :global / :local in both forms, nesting with &.
// Its verdict is also cross-checked against next's own compiled plugin, on the cases and on every real file.
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

// ---- tokenizer: the rule selectors of a stylesheet with their at-rule context and line
function skipString(text, i) {   // i at the quote; returns the index after the closing quote
  const q = text[i];
  for (let j = i + 1; j < text.length; j++) {
    if (text[j] === '\\') { j++; continue; }
    if (text[j] === q || text[j] === '\n') return j + 1;
  }
  return text.length;
}

export function ruleSelectors(css) {
  const out = [];
  const stack = [];   // {type: 'at', name} | {type: 'rule', selector, pure}
  let prelude = '';
  let start = 0;
  let line = 1;
  let i = 0;
  const lineAt = (from, to) => { for (let k = from; k < to; k++) if (css[k] === '\n') line++; };
  let counted = 0;
  const lineOf = (pos) => { lineAt(counted, pos); counted = pos; return line; };
  let paren = 0;
  while (i < css.length) {
    const c = css[i];
    if (c === '/' && css[i + 1] === '*') {
      const end = css.indexOf('*/', i + 2);
      i = end < 0 ? css.length : end + 2;
      prelude += ' ';
      continue;
    }
    if (c === '"' || c === "'") { const j = skipString(css, i); prelude += css.slice(i, j); i = j; continue; }
    if (c === '\\') { prelude += css.slice(i, i + 2); i += 2; continue; }
    if (c === '(') paren++;
    if (c === ')' && paren > 0) paren--;
    if (paren === 0 && c === '{') {
      const text = prelude.trim();
      const at = /^@([-\w]+)/.exec(text);
      if (at) stack.push({type: 'at', name: at[1].toLowerCase()});
      else {
        const parentRule = [...stack].reverse().find((s) => s.type === 'rule');
        const inKeyframes = stack.some((s) => s.type === 'at' && /keyframes$/.test(s.name));
        const entry = {type: 'rule', selector: text, pure: true};
        if (!inKeyframes && !/^:(export|import)\b/.test(text)) {
          const where = stack.filter((s) => s.type === 'at').map((s) => '@' + s.name);
          const bad = splitTopLevel(text).filter((s) => !selectorIsPure(s, parentRule ? parentRule.pure : false));
          entry.pure = bad.length === 0;
          out.push({selector: text, line: lineOf(start + prelude.search(/\S/)), at: where, impure: bad});
        }
        stack.push(entry);
      }
      prelude = ''; i++; start = i;
      continue;
    }
    if (paren === 0 && c === '}') { stack.pop(); prelude = ''; i++; start = i; continue; }
    if (paren === 0 && c === ';') { prelude = ''; i++; start = i; continue; }
    prelude += c;
    i++;
  }
  return out;
}

// split on commas outside (), [] and strings
export function splitTopLevel(sel) {
  const parts = [];
  let depth = 0;
  let cur = '';
  for (let i = 0; i < sel.length; i++) {
    const c = sel[i];
    if (c === '"' || c === "'") { const j = skipString(sel, i); cur += sel.slice(i, j); i = j - 1; continue; }
    if (c === '\\') { cur += sel.slice(i, i + 2); i++; continue; }
    if (c === '(' || c === '[') depth++;
    if ((c === ')' || c === ']') && depth > 0) depth--;
    if (c === ',' && depth === 0) { parts.push(cur.trim()); cur = ''; continue; }
    cur += c;
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts;
}

function closing(sel, open) {   // index of the ) matching the ( at `open`
  let depth = 0;
  for (let i = open; i < sel.length; i++) {
    const c = sel[i];
    if (c === '"' || c === "'") { i = skipString(sel, i) - 1; continue; }
    if (c === '\\') { i++; continue; }
    if (c === '(') depth++;
    if (c === ')' && --depth === 0) return i;
  }
  return sel.length;
}

// pseudo-classes whose argument is a selector list: their classes count as postcss-modules-local-by-default counts them
const SELECTOR_ARG = new Set(['is', 'where', 'not', 'has', 'matches', 'any', '-webkit-any', '-moz-any', 'host', 'host-context']);
const IDENT = /^(?:\\.|[-\w -￿])+/;

// true when the selector has a local class or id (or & under a pure parent rule), in the mode it starts in
export function selectorIsPure(sel, parentPure = false, startGlobal = false) {
  let global = startGlobal;
  let local = false;
  for (let i = 0; i < sel.length;) {
    const c = sel[i];
    if (c === '"' || c === "'") { i = skipString(sel, i); continue; }
    if (c === '[') {   // attribute selector: never a class
      let j = i + 1;
      while (j < sel.length && sel[j] !== ']') j = (sel[j] === '"' || sel[j] === "'") ? skipString(sel, j) : j + (sel[j] === '\\' ? 2 : 1);
      i = j + 1; continue;
    }
    if (c === '\\') { i += 2; continue; }
    if (c === '&') { if (parentPure) local = true; i++; continue; }
    if (c === '.' || c === '#') {
      const m = IDENT.exec(sel.slice(i + 1));
      if (m && !global) local = true;
      i += 1 + (m ? m[0].length : 0); continue;
    }
    if (c === ':') {
      const el = sel[i + 1] === ':';
      const nameStart = i + (el ? 2 : 1);
      const m = IDENT.exec(sel.slice(nameStart));
      const name = m ? m[0].toLowerCase() : '';
      let j = nameStart + name.length;
      const fn = sel[j] === '(';
      const end = fn ? closing(sel, j) : j - 1;
      const arg = fn ? sel.slice(j + 1, end) : '';
      if (!el && name === 'global') { if (!fn) global = true; }
      else if (!el && name === 'local') {   // next's plugin: :local(...) after a bare :global still leaves the selector impure
        if (fn) { if (!global && selectorIsPure(arg, parentPure, false)) local = true; } else global = false;
      }
      else if (!el && fn && SELECTOR_ARG.has(name)) {
        if (splitTopLevel(arg).some((s) => selectorIsPure(s, parentPure, global))) local = true;
      }
      i = fn ? end + 1 : j; continue;
    }
    i++;
  }
  return local;
}

export function impureSelectors(css) {
  return ruleSelectors(css).flatMap((r) => r.impure.map((s) => ({selector: s, line: r.line, at: r.at})));
}

// ---- next's own verdict (the plugin next build runs, in pure mode, on next's own postcss)
const nextRequire = createRequire(createRequire(path.join(WEB, 'package.json')).resolve('next/package.json'));
const postcss = nextRequire('postcss');
const localByDefault = nextRequire('next/dist/compiled/postcss-modules-local-by-default');
function nextVerdict(css, from = 'case.module.css') {
  try { postcss([localByDefault({mode: 'pure'})]).process(css, {from}).css; return 'pure'; }
  catch (e) { if (/is not pure|not pure/.test(String(e.message))) return 'impure'; throw e; }
}

function moduleFiles(dir, acc = []) {
  for (const e of fs.readdirSync(dir, {withFileTypes: true})) {
    if (e.name === 'node_modules' || e.name === '.next' || e.name.startsWith('.next')) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) moduleFiles(p, acc);
    else if (e.name.endsWith('.module.css')) acc.push(p);
  }
  return acc;
}

const CASES = [
  // [css, pure?]
  [".oiTable [data-atm='true'] > td, .bgrid [data-atm='true'] > td { background: red; }", true],
  ["[data-atm='true'] > td { background: red; }", false],   // the 17 Nov selector
  ['.oiTable [data-atm=\'true\'] > td { color: red; }', true],
  [':is(td, th).x { color: red; }', true],
  [':global(.dark) .card { color: red; }', true],
  [':global(.dark) td { color: red; }', false],
  [':global .dark .card { color: red; }', false],          // bare :global: the rest of the selector is global
  [':global .dark :local(.card) { color: red; }', false],  // next build rejects it too (cross-checked below)
  [':global .dark :local .card { color: red; }', true],
  [':where(.a, .b) td { color: red; }', true],
  [':where(td, th) > span { color: red; }', false],
  ['td:not(.x) { color: red; }', true],                    // local-by-default localizes a class inside :not(...)
  ['main:has(> .row) { color: red; }', true],
  ['#panel td { color: red; }', true],
  ['.a, td { color: red; }', false],                        // each comma-separated selector on its own
  ['.a::before, .b:hover::after { content: "{td}"; }', true],
  ["[data-x='.y'] td { color: red; }", false],              // a class inside an attribute value is not a class
  ['/* td { } */ .a { color: red; }', true],                // a comment is not a rule
  ['@media (max-width: 600px) { .a td { color: red; } td { color: blue; } }', false],
  ['@media (max-width: 600px) { @supports (display: grid) { .a td { color: red; } } }', true],
  ['@container card (min-width: 20rem) { .a { color: red; } }', true],
  ['@layer base { .a { color: red; } }', true],
  ['@keyframes pulse { from { opacity: 0; } 50% { opacity: .5; } to { opacity: 1; } } .a { animation: pulse 1s; }', true],
  ['.a { color: red; & td { color: blue; } }', true],
  [':export { primary: red; } .a { color: red; }', true],
  [".a { background: url('x{y}.png'); } .b { content: '}'; }", true],
];

describe('T-3796 CSS modules are pure (next build pure mode)', () => {
  it.each(CASES)('tokenizer: %s -> pure %s', (css, pure) => {
    const bad = impureSelectors(css);
    expect(bad.length === 0, JSON.stringify(bad)).toBe(pure);
  });

  it('agrees with next build\'s own plugin on every case it can parse', () => {
    for (const [css, pure] of CASES) {
      if (css.includes('& td')) continue;   // CSS nesting: next's postcss-preset-env unnests it before this plugin runs
      expect(`${css} -> ${nextVerdict(css)}`).toBe(`${css} -> ${pure ? 'pure' : 'impure'}`);
    }
  });

  it('names the selector and its line', () => {
    const bad = impureSelectors('.a { color: red; }\n\n@media (max-width: 600px) {\n  [data-atm=\'true\'] > td { color: red; }\n}\n');
    expect(bad).toEqual([{selector: "[data-atm='true'] > td", line: 4, at: ['@media']}]);
  });

  const files = moduleFiles(WEB);
  it('finds the client\'s CSS modules', () => {
    expect(files.length).toBeGreaterThan(20);
  });

  it('every *.module.css of the client has only pure selectors (else next build fails the deploy)', () => {
    const problems = [];
    for (const f of files) {
      const rel = path.relative(WEB, f).split(path.sep).join('/');
      for (const b of impureSelectors(fs.readFileSync(f, 'utf8'))) {
        problems.push(`${rel}:${b.line} "${b.selector}" has no local class or id (add the table's or card's own class)`);
      }
    }
    expect(problems).toEqual([]);
  });

  it('next build\'s own plugin accepts every *.module.css of the client', () => {
    const rejected = files.filter((f) => nextVerdict(fs.readFileSync(f, 'utf8'), f) !== 'pure')
      .map((f) => path.relative(WEB, f).split(path.sep).join('/'));
    expect(rejected).toEqual([]);
  });
});
