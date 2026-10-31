// T-1638: the empty-area measure (largest empty rectangle on a page) has one copy, tests/e2e/support/empty-area.ts.
// Before this ticket the Trades, Market Insight and Dashboard specs each carried their own copy, and they drifted apart
// (different surfaces counted, ratio vs px²). Any other browser-test file that defines it fails here.
import {existsSync, readdirSync, readFileSync, statSync} from 'node:fs';
import {join, relative} from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const WEB = fileURLToPath(new URL('..', import.meta.url));
const HELPER = join(WEB, 'tests', 'e2e', 'support', 'empty-area.ts');
// The client's specs, and the Desk browser suites at the repository root when this is the whole repository.
const ROOTS = [join(WEB, 'tests'), join(WEB, '..', '..', 'tests', 'e2e')].filter(existsSync);

// A definition: a function or const named like the measure, or the histogram step of the maximal-rectangle search.
const DEFINES = [
  /function\s+\w*[Ee]mpty_?[Aa]rea\w*\s*\(/,
  /(?:const|let|var)\s+\w*[Ee]mpty_?[Aa]rea\w*\s*=\s*(?:async\s*)?(?:\([^)]*\)\s*=>|function)/,
  /\[stack\[stack\.length\s*-\s*1\]\]\s*>=\s*cur/,
];

function files(dir) {
  return readdirSync(dir).flatMap(name => {
    const path = join(dir, name);
    if (name === 'node_modules' || name.startsWith('.')) return [];
    if (statSync(path).isDirectory()) return files(path);
    return /\.(?:[cm]?js|jsx|ts|tsx)$/.test(name) ? [path] : [];
  });
}

describe('T-1638 one empty-area measure', () => {
  it('only tests/e2e/support/empty-area.ts defines it', () => {
    const copies = ROOTS.flatMap(files)
      .filter(path => path !== HELPER && path !== fileURLToPath(import.meta.url))
      .filter(path => DEFINES.some(rx => rx.test(readFileSync(path, 'utf8'))))
      .map(path => relative(WEB, path).replace(/\\/g, '/'));
    expect(copies).toEqual([]);
  });

  it('the shared helper still defines it (the guard is not looking at nothing)', () => {
    const source = readFileSync(HELPER, 'utf8');
    expect(DEFINES[0].test(source) && DEFINES[2].test(source)).toBe(true);
  });
});
