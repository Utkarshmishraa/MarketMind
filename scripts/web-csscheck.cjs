#!/usr/bin/env node
// T-3796 (17 Nov 2026 06:44: gate PASSED, then the deploy's web image build failed on `Selector "[data-atm='true'] > td"
// is not pure` in a CSS module and rolled back; the gate's only next build sits in the browser set, off until 2 Dec):
// the CSS compile check of the change-impact gate (scripts/impact-gate.sh, TYPECHECK line of the plan, beside the type
// check), whatever deploy/ops.conf PLAYWRIGHT_OFF_UNTIL says. Every stylesheet of the client goes through the CSS
// pipeline next build runs, taken from the client's own next (no copy of its settings): next's PostCSS with its plugins
// (next/dist/build/webpack/config/blocks/css lazyPostCSS: the project's postcss config or next's defaults, flexbugs-fixes
// and preset-env, for the browsers next/dist/build/utils getSupportedBrowsers reads), then for a *.module.css the
// css-loader modules plugins in next's 'pure' mode (values, local-by-default, extract-imports, scope). So it fails where
// the deploy build fails on a stylesheet (a syntax error, an impure selector), in seconds, and writes nothing.
//   node scripts/web-csscheck.cjs <client dir>   -> [PASS] ... (exit 0) | the errors + [FAIL] ... (exit 1); 2 = setup
'use strict';
const fs = require('fs');
const path = require('path');

const dir = path.resolve(process.argv[2] || '.');
const t0 = Date.now();
let req;
try {
  req = (m) => require(require.resolve(m, { paths: [dir] }));
  req('next/package.json');
} catch (e) {
  console.log(`[FAIL] web CSS check: no next in ${dir}/node_modules (${e.message.split('\n')[0]})`);
  process.exit(2);
}

function stylesheets(d, acc = []) {
  for (const e of fs.readdirSync(d, { withFileTypes: true })) {
    if (e.name === 'node_modules' || e.name.startsWith('.next') || e.name === '.git') continue;
    const p = path.join(d, e.name);
    if (e.isDirectory()) stylesheets(p, acc);
    else if (e.name.endsWith('.css')) acc.push(p);
  }
  return acc;
}

(async () => {
  let pipeline;
  try {
    const { lazyPostCSS } = req('next/dist/build/webpack/config/blocks/css');
    const { getSupportedBrowsers } = req('next/dist/build/utils');
    const { postcss, postcssWithPlugins } = await lazyPostCSS(dir, getSupportedBrowsers(dir, false), false, false);
    const modules = [
      req('next/dist/compiled/postcss-modules-values'),
      req('next/dist/compiled/postcss-modules-local-by-default')({ mode: 'pure' }),
      req('next/dist/compiled/postcss-modules-extract-imports')(),
      req('next/dist/compiled/postcss-modules-scope')({ generateScopedName: (name) => name }),
    ];
    pipeline = { postcssWithPlugins, cssModules: postcss(modules) };
  } catch (e) {
    console.log(`[FAIL] web CSS check: next's CSS pipeline did not load (${String(e.message).split('\n')[0]})`);
    process.exit(2);
  }
  const files = stylesheets(dir);
  const errors = [];
  let modules = 0;
  for (const f of files) {
    const rel = path.relative(dir, f).split(path.sep).join('/');
    try {
      const compiled = await pipeline.postcssWithPlugins.process(fs.readFileSync(f, 'utf8'), { from: f });
      if (f.endsWith('.module.css')) {
        modules++;
        await pipeline.cssModules.process(compiled.css, { from: f });
      }
    } catch (e) {
      const where = e.line ? `${rel}:${e.line}` : rel;
      errors.push(`${where}: ${e.reason || String(e.message).split('\n')[0]}`);
    }
  }
  const secs = ((Date.now() - t0) / 1000).toFixed(1);
  if (errors.length) {
    for (const line of errors.slice(0, 40)) console.log(line);
    console.log(`[FAIL] web CSS check: ${errors.length} stylesheet(s) next build rejects (${files.length} stylesheets, ${secs} s)`);
    process.exit(1);
  }
  console.log(`[PASS] web CSS check: ${files.length} stylesheets (${modules} CSS modules, pure mode) compile as in next build, ${secs} s`);
})();
