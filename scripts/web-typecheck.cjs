#!/usr/bin/env node
// T-3643 (15 Nov 2026: gate PASSED 82cf46f3, then the deploy's web image build failed on a TypeScript error and rolled
// back): the web type check of the change-impact gate (scripts/impact-gate.sh, TYPECHECK line of the plan), on its own,
// whatever deploy/ops.conf PLAYWRIGHT_OFF_UNTIL says. It runs the check `next build` runs before it builds: the client's
// own TypeScript on its tsconfig.json, every file of the program, with next's filter (no diagnostics from test or spec
// files, __tests__ or __mocks__: next/dist/lib/typescript/runTypeCheck.js), so it fails exactly where the deploy build
// would fail on types, and never writes into the client folder (no emit, no .tsbuildinfo).
// T-4123: then the JSDoc check of the client's JavaScript, tsconfig.checkjs.json beside it (checkJs on lib/ first, the
// same filter; a JS file not yet clean carries `// @ts-nocheck` until its turn in the conversion order). It is required
// when the client has one: a client with only tsconfig.json (older commits, the test fixtures) runs the first check alone.
//   node scripts/web-typecheck.cjs <client dir>      -> [PASS] ... (exit 0) | the errors + [FAIL] ... (exit 1); 2 = setup
'use strict';
const fs = require('fs');
const path = require('path');

const dir = path.resolve(process.argv[2] || '.');
let ts;
try {
  ts = require(require.resolve('typescript', { paths: [dir] }));
} catch (e) {
  console.log(`[FAIL] web type check: no typescript in ${dir}/node_modules (${e.message.split('\n')[0]})`);
  process.exit(2);
}
const host = { getCanonicalFileName: (f) => f, getCurrentDirectory: () => dir, getNewLine: () => '\n' };
// next's own filter (runTypeCheck.js ignoreRegex): its build never fails on a test or spec file's types
const IGNORED = /[\\/]__(?:tests|mocks)__[\\/]|(?<=[\\/.])(?:spec|test)\.[^\\/]+$/;

/** {files, errors} of one tsconfig, or exit 2 when it does not parse. */
function check(cfgPath, name) {
  const read = ts.readConfigFile(cfgPath, ts.sys.readFile);
  if (read.error) {
    console.log(ts.formatDiagnostics([read.error], host));
    console.log(`[FAIL] ${name}: ${cfgPath} does not parse`);
    process.exit(2);
  }
  const parsed = ts.parseJsonConfigFileContent(read.config, ts.sys, path.dirname(cfgPath), undefined, cfgPath);
  const options = { ...parsed.options, noEmit: true, incremental: false };
  delete options.tsBuildInfoFile;
  const program = ts.createProgram(parsed.fileNames, options);
  const errors = parsed.errors.concat(ts.getPreEmitDiagnostics(program))
    .filter((d) => d.category === ts.DiagnosticCategory.Error && !(d.file && IGNORED.test(d.file.fileName)));
  return { files: parsed.fileNames.length, errors };
}

const cfgPath = ts.findConfigFile(dir, ts.sys.fileExists, 'tsconfig.json');
if (!cfgPath) {
  console.log(`[FAIL] web type check: no tsconfig.json in ${dir}`);
  process.exit(2);
}
const main = check(cfgPath, 'web type check');
if (main.errors.length) {
  console.log(ts.formatDiagnostics(main.errors.slice(0, 40), host));
  console.log(`[FAIL] web type check: ${main.errors.length} TypeScript error(s) that fail next build (TypeScript ${ts.version})`);
  process.exit(1);
}
console.log(`[PASS] web type check: ${main.files} files, 0 errors (TypeScript ${ts.version}, as next build)`);

const jsPath = path.join(path.dirname(cfgPath), 'tsconfig.checkjs.json');
if (!fs.existsSync(jsPath)) process.exit(0);
const js = check(jsPath, 'web JSDoc check');
if (js.errors.length) {
  console.log(ts.formatDiagnostics(js.errors.slice(0, 40), host));
  console.log(`[FAIL] web JSDoc check: ${js.errors.length} error(s) in the JavaScript of tsconfig.checkjs.json (TypeScript ${ts.version})`);
  process.exit(1);
}
console.log(`[PASS] web JSDoc check: ${js.files} files, 0 errors (tsconfig.checkjs.json, checkJs)`);
