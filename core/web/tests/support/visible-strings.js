// The one scanner of the strings a web source can show (T-2508 codenames, R11-12 ids on screen): string and template
// literals and JSX text, never comments or identifiers.
import {readdirSync, statSync} from 'node:fs';
import path from 'node:path';
import ts from 'typescript';

/** Every .js/.jsx/.ts/.tsx/.cjs/.mjs file under `dir` (node_modules left out). */
export const sourceFiles = dir => readdirSync(dir).flatMap(name => {
  const full = path.join(dir, name);
  if (statSync(full).isDirectory()) return name === 'node_modules' ? [] : sourceFiles(full);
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
