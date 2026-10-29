#!/usr/bin/env node
// T-2135 (29 Oct 2026): does an installed node_modules match a package-lock? The gate linked a shared WSL
// node_modules whose xlsx was 0.18.5 while the lock pins the SheetJS 0.20.3 tarball, so the portfolio-xlsx Vitest
// failed outside any change. nm_for (scripts/nm-cache.sh) uses this instead of comparing lock FILES, which says
// nothing about what is actually installed.
//   node scripts/nm-check.cjs <package-lock.json> <node_modules>
// Exit 0: every package the lock installs is present at the locked version. Exit 1: a [FAIL] line naming each
// differing or missing package (installed vs lock). Exit 2: usage, or a lock without a "packages" map.
'use strict';
const fs = require('node:fs');
const path = require('node:path');

const [lockPath, nmRoot] = process.argv.slice(2);
if (!lockPath || !nmRoot) { console.error('usage: nm-check.cjs <package-lock.json> <node_modules>'); process.exit(2); }
let lock;
try { lock = JSON.parse(fs.readFileSync(lockPath, 'utf8')); } catch (e) { console.error(`[FAIL] nm-check: cannot read ${lockPath}: ${e.message}`); process.exit(2); }
if (!lock.packages || typeof lock.packages !== 'object') { console.error(`[FAIL] nm-check: ${lockPath} has no "packages" map (lockfileVersion >= 2 needed)`); process.exit(2); }

const PREFIX = 'node_modules/';
const bad = [];
let checked = 0;
for (const [key, entry] of Object.entries(lock.packages)) {
  if (!key.startsWith(PREFIX) || !entry || entry.link || !entry.version) continue;
  let installed = null;
  try { installed = JSON.parse(fs.readFileSync(path.join(nmRoot, key.slice(PREFIX.length), 'package.json'), 'utf8')).version; } catch { installed = null; }
  if (installed === null && entry.optional) continue;   // platform-only optional packages (e.g. other-OS binaries)
  checked += 1;
  if (installed !== entry.version) bad.push(`${key.slice(PREFIX.length)} installed ${installed ?? 'MISSING'}, lock ${entry.version}`);
}
if (bad.length) {
  const shown = bad.slice(0, 10).join('; ') + (bad.length > 10 ? `; +${bad.length - 10} more` : '');
  console.error(`[FAIL] node_modules ${nmRoot} do not match ${lockPath} (${bad.length} of ${checked}): ${shown}`);
  process.exit(1);
}
console.error(`[nm-check] OK ${checked} packages in ${nmRoot} match ${lockPath}`);
