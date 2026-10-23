// T-1398: the Desk inside the web app (/orchestrator-ui) loads the one-layout components and the shared core through
// this origin. The rewrites name each file, the core goes through /ui-core/:file, and the web app serves nothing of its
// own at those paths (Next applies rewrites after its own pages, so a page there would shadow the Desk's file).
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const {ROOT_FILES, UI_CORE_PREFIX, orchestratorRewrites} = require('../lib/orchestrator-routes.cjs');
const WEB = path.resolve(__dirname, '..');

describe('Desk one-layout files through the web origin', () => {
  it('rewrites the components, tokens, layout numbers and the shared core to the Orchestrator', () => {
    for (const f of ['ui-tokens.css', 'ui-layout.js', 'ui-kpi.js', 'ui-grid.js', 'ui-drawer.js']) expect(ROOT_FILES).toContain(f);
    expect(ROOT_FILES).not.toContain('ui-market.js');   // T-1401: the stand-alone Desk panel is retired
    const rules = orchestratorRewrites('http://127.0.0.1:8001/');
    expect(rules).toContainEqual({source: `${UI_CORE_PREFIX}/:file`, destination: 'http://127.0.0.1:8001/ui-core/:file'});
    expect(rules).toContainEqual({source: '/ui-kpi.js', destination: 'http://127.0.0.1:8001/ui-kpi.js'});
  });

  it('has no web page, route or public file at those paths', () => {
    expect(fs.existsSync(path.join(WEB, 'app', 'ui-core'))).toBe(false);
    for (const f of ROOT_FILES.filter((x) => x.startsWith('ui-'))) {
      expect(fs.existsSync(path.join(WEB, 'public', f))).toBe(false);
      expect(fs.existsSync(path.join(WEB, 'app', f.replace(/\.(js|css)$/, '')))).toBe(false);
    }
  });

  it('every Desk component file it names exists', () => {
    const dash = path.resolve(WEB, '..', 'orchestrator', 'dashboard');
    for (const f of ['ui-tokens.css', 'ui-kpi.js', 'ui-grid.js', 'ui-drawer.js']) expect(fs.existsSync(path.join(dash, f))).toBe(true);
    expect(fs.existsSync(path.join(WEB, 'lib', 'ui-layout.js'))).toBe(true);
  });
});
