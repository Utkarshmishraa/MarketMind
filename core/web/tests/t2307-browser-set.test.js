// T-2307 (owner 29 Oct 2026): Playwright is a small browser-only set. Its one list is BROWSER_SET in playwright.config.ts
// (one reason per spec); the config runs exactly that list. A spec file not on the list would never run, and a listed
// name without its file would be a check that silently went away: both fail here, on every unit run.
import {readdirSync, readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const here = path.dirname(fileURLToPath(import.meta.url));
const config = readFileSync(path.join(here, '../playwright.config.ts'), 'utf8');
const block = config.slice(config.indexOf('export const BROWSER_SET'), config.indexOf('};', config.indexOf('export const BROWSER_SET')));
const listed = [...block.matchAll(/^ {2}'([\w.-]+\.spec\.ts)': '([^']+)',$/gm)].map(m => ({spec: m[1], why: m[2]}));
const files = readdirSync(path.join(here, 'e2e')).filter(f => f.endsWith('.spec.ts'));

describe('the Playwright browser set', () => {
  it('lists every spec file once, each with its reason, and no name without a file', () => {
    expect(listed.length).toBeGreaterThan(0);
    expect(listed.map(l => l.spec).sort()).toEqual([...files].sort());
    expect(new Set(listed.map(l => l.spec)).size).toBe(listed.length);
    for (const l of listed) expect(l.why.length, l.spec).toBeGreaterThan(20);
  });
  it('stays small (owner 29 Oct: about 30-40 browser specs)', () => {
    expect(listed.length).toBeLessThanOrEqual(40);
  });
  it('the config runs exactly that list', () => {
    expect(config).toMatch(/testMatch: Object\.keys\(BROWSER_SET\)\.map\(spec => `\*\*\/\$\{spec\}`\),/);
  });
});
