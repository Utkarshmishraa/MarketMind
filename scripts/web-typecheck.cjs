#!/usr/bin/env node
// T-3643 (15 Nov 2026: gate PASSED 82cf46f3, then the deploy's web image build failed on a TypeScript error and rolled
// back): the web type check of the change-impact gate (scripts/impact-gate.sh, TYPECHECK line of the plan), on its own,
// whatever deploy/ops.conf PLAYWRIGHT_OFF_UNTIL says. It runs the check `next build` runs before it builds: the client's
// own TypeScript on its tsconfig.json, every file of the program, with next's filter (no diagnostics from test or spec
// files, __tests__ or __mocks__: next/dist/lib/typescript/runTypeCheck.js), so it fails exactly where the deploy build
// would fail on types, and never writes into the client folder (no emit, no .tsbuildinfo).
//   node scripts/web-typecheck.cjs <client dir>      -> [PASS] ... (exit 0) | the errors + [FAIL] ... (exit 1); 2 = setup
'use strict';
const path = require('path');

const dir = path.resolve(process.argv[2] || '.');
let ts;
try {
  ts = require(require.resolve('typescript', { paths: [dir] }));
} catch (e) {
  console.log(`[FAIL] web type check: no typescript in ${dir}/node_modules (${e.message.split('\n')[0]})`);
  process.exit(2);
}
const cfgPath = ts.findConfigFile(dir, ts.sys.fileExists, 'tsconfig.json');
if (!cfgPath) {
  console.log(`[FAIL] web type check: no tsconfig.json in ${dir}`);
  process.exit(2);
}
const read = ts.readConfigFile(cfgPath, ts.sys.readFile);
const host = { getCanonicalFileName: (f) => f, getCurrentDirectory: () => dir, getNewLine: () => '\n' };
if (read.error) {
  console.log(ts.formatDiagnostics([read.error], host));
  console.log(`[FAIL] web type check: ${cfgPath} does not parse`);
  process.exit(2);
}
const parsed = ts.parseJsonConfigFileContent(read.config, ts.sys, path.dirname(cfgPath));
const options = { ...parsed.options, noEmit: true, incremental: false };
delete options.tsBuildInfoFile;
const program = ts.createProgram(parsed.fileNames, options);
// next's own filter (runTypeCheck.js ignoreRegex): its build never fails on a test or spec file's types
const IGNORED = /[\\/]__(?:tests|mocks)__[\\/]|(?<=[\\/.])(?:spec|test)\.[^\\/]+$/;
const errors = parsed.errors.concat(ts.getPreEmitDiagnostics(program))
  .filter((d) => d.category === ts.DiagnosticCategory.Error && !(d.file && IGNORED.test(d.file.fileName)));
if (errors.length) {
  console.log(ts.formatDiagnostics(errors.slice(0, 40), host));
  console.log(`[FAIL] web type check: ${errors.length} TypeScript error(s) that fail next build (TypeScript ${ts.version})`);
  process.exit(1);
}
console.log(`[PASS] web type check: ${parsed.fileNames.length} files, 0 errors (TypeScript ${ts.version}, as next build)`);
