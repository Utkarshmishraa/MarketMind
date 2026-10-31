import fs from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
const shell = fs.readFileSync(path.resolve(__dirname, '../components/shell/Shell.module.css'), 'utf8');
describe('T-2086 the shell owns vertical page scrolling', () => {
  it('gives every route the same vertical scroll surface, including template pages', () => {
    const content = [...shell.matchAll(/\.content\s*\{([^}]+)\}/g)].at(-1)?.[1] || '';
    expect(content).toMatch(/overflow-y:\s*auto/);
    expect(content).toMatch(/overflow-x:\s*hidden/);
    const template = shell.match(/\.content:has\(:global\(\.ui-page\)\)\s*\{([^}]+)\}/)?.[1] || '';
    expect(template).not.toMatch(/overflow:\s*(?:hidden|clip)/);
  });
});
