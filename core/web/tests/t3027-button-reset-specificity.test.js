// Owner 6 Nov 2026 ("system page login button for kite looks all white and no text is visible", "similar issue on
// other buttons too"). Root cause: a module's reset `.root button { color: inherit }` (specificity 0,1,1) outranked the
// button's own class (`.pri { color: var(--onpri) }`, 0,1,0), so an accent button kept its near-white background and
// lost its dark text. A reset that sets colour on elements must sit in :where(...) so every component class wins.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const files = dir => fs.readdirSync(dir, {withFileTypes: true}).flatMap(e => e.isDirectory()
  ? (e.name === 'node_modules' || e.name.startsWith('.') ? [] : files(path.join(dir, e.name)))
  : e.name.endsWith('.css') ? [path.join(dir, e.name)] : []);

describe('T-3027 a scoped element reset never outranks a button class', () => {
  it('every "<.class> button|a|select|input { color: inherit }" reset is wrapped in :where()', () => {
    const bad = [];
    for (const f of [...files(path.join(web, 'components')), ...files(path.join(web, 'app'))]) {
      const css = fs.readFileSync(f, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
      for (const rule of css.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
        if (!/(^|;)\s*color\s*:\s*inherit/.test(rule[2])) continue;
        for (const sel of rule[1].split(',').map(s => s.trim())) {
          if (/^\.[\w-]+\s+(button|a|select|input|textarea)$/.test(sel)) bad.push(`${path.relative(web, f)}: ${sel}`);
        }
      }
    }
    expect(bad).toEqual([]);
  });
  it('the Kite card primary button keeps its own text colour', () => {
    const css = fs.readFileSync(path.join(web, 'components/settings/Settings.module.css'), 'utf8');
    expect(css).toMatch(/:where\(\.root\) button/);
    expect(css).toMatch(/\.pri \{[^}]*color: var\(--onpri\)/);
  });
});

describe('Kite step 2 when connected (owner 6 Nov: "after login it ask me to login again")', () => {
  it('says it is done and labels the re-login as only for a logout', () => {
    const model = fs.readFileSync(path.join(web, 'components/settings/model.js'), 'utf8');
    const section = fs.readFileSync(path.join(web, 'components/settings/KiteSection.jsx'), 'utf8');
    expect(model).toMatch(/code: 'CONNECTED'.*login: 'Log in again if logged out'/);
    expect(section).toMatch(/connected \? <p[^>]*data-testid="kite-step2-done">Done · valid until/);
  });
});
