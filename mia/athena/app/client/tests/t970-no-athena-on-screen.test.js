// T-970 (owner, 17 Oct 2026: "there is no athena now ... please correct that as well"): "Athena" is a retired
// product name. It may stay in folder names, import paths, env var names, internal keys and code comments, but no
// text the web app can show (page text, labels, tooltips, error messages, source labels) may carry it. Every
// string literal, template part and JSX text in app/**, components/** and lib/** is parsed (TypeScript's parser,
// so comments are never read) and checked.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';
import { describe, expect, it } from 'vitest';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const WORD = /\bAthena\b/;
const ENV_NAME = /^[A-Z0-9_]+$/;   // e.g. ATHENA_API_BASE_URL (case-sensitive WORD never matches it anyway)

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === 'node_modules' ? [] : walk(full);
    return /\.(js|jsx|ts|tsx|mjs)$/.test(entry.name) ? [full] : [];
  });
}

function isModulePath(node) {
  const parent = node.parent;
  if (!parent) return false;
  if (ts.isImportDeclaration(parent) || ts.isExportDeclaration(parent)) return parent.moduleSpecifier === node;
  if (ts.isCallExpression(parent)) {
    const callee = parent.expression;
    return callee.kind === ts.SyntaxKind.ImportKeyword || (ts.isIdentifier(callee) && callee.text === 'require');
  }
  return false;
}

/** Every user-visible-capable text in one source file that contains "Athena": [{line, text}]. */
export function athenaTexts(fileName, source) {
  const kind = /\.tsx$/.test(fileName) ? ts.ScriptKind.TSX : /\.ts$/.test(fileName) ? ts.ScriptKind.TS : ts.ScriptKind.JSX;
  const sf = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true, kind);
  const found = [];
  const visit = (node) => {
    let text = null;
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) text = isModulePath(node) || ENV_NAME.test(node.text) ? null : node.text;
    else if (ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) text = node.text;
    else if (ts.isJsxText(node)) text = node.text;
    if (text && WORD.test(text)) found.push({ line: sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1, text: text.trim().slice(0, 160) });
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

describe('T-970: the retired name "Athena" is not shown anywhere in the web app', () => {
  it('the scanner reads strings, templates and JSX text but never comments, imports or env var names', () => {
    const sample = [
      "// Athena comment", "/* Athena block */", "import x from '@/athena/thing';", "const env = 'ATHENA_API_BASE_URL';",
      "const m = require('../athena/x');", "const ok = requestAthena();",
      "const a = 'Athena is down';", "const b = `HTTP ${s} from Athena`;", "const c = <p>Kite redirects back to Athena</p>;",
      "const d = <a title=\"Athena status\" />;",
    ].join('\n');
    expect(athenaTexts('sample.jsx', sample).map((f) => f.line)).toEqual([7, 8, 9, 10]);
  });

  it('no string, template or JSX text in app/, components/ or lib/ says "Athena"', () => {
    const files = ['app', 'components', 'lib'].flatMap((dir) => walk(path.join(ROOT, dir)));
    expect(files.length).toBeGreaterThan(50);
    const found = files.flatMap((file) => athenaTexts(file, fs.readFileSync(file, 'utf8'))
      .map((f) => `${path.relative(ROOT, file)}:${f.line} ${f.text}`));
    expect(found).toEqual([]);
  });
});
