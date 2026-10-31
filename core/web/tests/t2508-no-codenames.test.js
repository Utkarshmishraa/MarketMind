import {describe, expect, it} from 'vitest';
import {readFileSync, readdirSync, statSync} from 'node:fs';
import path from 'node:path';
import ts from 'typescript';

// T-2508 (owner 31 Oct 2026): the product is MarketMind; the old codenames "MIA" and "AIAD" never reach the screen.
// Every string the web can show is scanned: string and template literals and JSX text in the components, the lib view
// models (desk-logic and ui-core included), the hooks and the app pages. Comments are not visible and are not scanned;
// names that only CONTAIN a codename (MIA_RULE, MIA_STOP_REACHED, owner 'mia') are data keys, not words. Served text
// from the services is guarded by tests/ops/architecture/test_t2508_no_codenames.py.
// ALLOWED is for stored or data identifiers only, each with its reason; it only shrinks (an unused entry fails).
const WEB = path.resolve(__dirname, '..');
const DIRS = ['components', 'lib', 'hooks', 'app'];
const WORD = /\b(?:MIA|AIAD)\b/;
const SERVICE_WORD = /\b(?:Orchestrator|Signal [Ee]ngine)\b/;
const OTHER_AGENT = /^(?:components\/(?:system|backtesting|paper-ledger|ai)\/)/;
const ALLOWED = {
  // 'relative/path.js': {strings: ['exact string'], why: '...'}
};

const files = dir => readdirSync(dir).flatMap(name => {
  const full = path.join(dir, name);
  if (statSync(full).isDirectory()) return name === 'node_modules' ? [] : files(full);
  return /\.(?:js|jsx|ts|tsx|cjs|mjs)$/.test(name) ? [full] : [];
});

/** Every visible literal of one source file: {line, text}. */
export function visibleStrings(fileName, source) {
  const kind = /\.tsx$/.test(fileName) ? ts.ScriptKind.TSX : /\.ts$/.test(fileName) ? ts.ScriptKind.TS : ts.ScriptKind.JSX;
  const sf = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true, kind);
  const out = [];
  const visit = node => {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) || ts.isTemplateHead(node)
      || ts.isTemplateMiddle(node) || ts.isTemplateTail(node) || ts.isJsxText(node)) {
      out.push({line: sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1, text: node.text});
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return out;
}

function scan() {
  const hits = [], used = new Set();
  for (const file of DIRS.flatMap(d => files(path.join(WEB, d)))) {
    const rel = path.relative(WEB, file).split(path.sep).join('/');
    for (const {line, text} of visibleStrings(file, readFileSync(file, 'utf8'))) {
      if (!WORD.test(text) && (OTHER_AGENT.test(rel) || !SERVICE_WORD.test(text))) continue;
      // These are legacy input keys translated to plain output, never displayed themselves.
      if (rel === 'lib/ui-core/plain-words.js' && ['Orchestrator regime snapshot', 'Orchestrator session outcomes', 'Orchestrator inbox'].includes(text)) continue;
      if (ALLOWED[rel]?.strings.includes(text)) { used.add(`${rel}\0${text}`); continue; }
      hits.push(`${rel}:${line}: ${JSON.stringify(text.slice(0, 120))}`);
    }
  }
  return {hits, used};
}

describe('no product codename on screen (T-2508)', () => {
  it('no visible web string uses retired product or service names', () => {
    expect(scan().hits).toEqual([]);
  });

  it('every allowed entry is a data identifier still in use, with its reason', () => {
    const {used} = scan();
    for (const [rel, {strings, why}] of Object.entries(ALLOWED)) {
      expect(why.length).toBeGreaterThan(40);
      for (const s of strings) expect(used.has(`${rel}\0${s}`), `${rel}: ${s}`).toBe(true);
    }
  });

  it('sees strings, templates and JSX text but not comments or identifiers', () => {
    const src = [
      '// MIA comment', "const a = 'MIA rule stop';", 'const b = `x ${1} AIAD y`;', 'const k = "MIA_RULE";',
      "const owner = 'mia';", 'const el = <h3>Your day vs MIA</h3>;', '/* AIAD block */',
    ].join('\n');
    expect(SERVICE_WORD.test('Orchestrator unavailable')).toBe(true);
    expect(SERVICE_WORD.test('Signal engine unavailable')).toBe(true);
    expect(SERVICE_WORD.test('Signal Engine unavailable')).toBe(true);
    expect(SERVICE_WORD.test('orchestrator_evidence')).toBe(false);
    const found = visibleStrings('x.jsx', src).filter(s => WORD.test(s.text)).map(s => s.line);
    expect(found).toEqual([2, 3, 6]);
  });
});
