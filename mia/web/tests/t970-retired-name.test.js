// T-970 / T-1200 (owner, 17 Oct and 21-22 Oct 2026: the old product name is now MIA and is removed completely): the retired
// product name is gone from the web app: no page text, label, route, env name, browser key, identifier or comment carries
// it (the pre-T-503 browser holdings import is retired too).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const RETIRED = ['ath', 'ena'].join('');   // spelled in parts so this guard does not match itself
const NAME = new RegExp(RETIRED, 'i');
const SKIP_DIRS = new Set(['node_modules', '.next', '__screenshots__', 'test-results', 'playwright-report']);

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return SKIP_DIRS.has(entry.name) || entry.name.startsWith('.next') ? [] : walk(full);
    return /\.(js|jsx|ts|tsx|mjs|cjs|css|json|md)$/.test(entry.name) ? [full] : [];
  });
}

describe('T-1200: the retired product name is gone from the web app', () => {
  it('no source, test, style or config file in mia/web names it', () => {
    const files = [...['app', 'components', 'hooks', 'lib', 'scripts', 'tests'].flatMap((dir) => walk(path.join(ROOT, dir))),
      ...['package.json', 'next.config.js', 'middleware.js', 'playwright.config.ts', 'playwright.verification.config.ts',
        'vitest.config.js', 'jsconfig.json', 'tsconfig.json'].map((name) => path.join(ROOT, name)).filter((file) => fs.existsSync(file))];
    expect(files.length).toBeGreaterThan(200);
    const found = files.flatMap((file) => fs.readFileSync(file, 'utf8').split('\n')
      .map((line, index) => ({ line, index }))
      .filter(({ line }) => NAME.test(line))
      .map(({ line, index }) => `${path.relative(ROOT, file)}:${index + 1} ${line.trim().slice(0, 120)}`));
    expect(found).toEqual([]);
  });
});
