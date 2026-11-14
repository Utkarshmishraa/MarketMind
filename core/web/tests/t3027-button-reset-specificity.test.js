// Owner 6 Nov 2026 ("system page login button for kite looks all white and no text is visible", "similar issue on
// other buttons too"). Root cause: a module's reset `.root button { color: inherit }` (specificity 0,1,1) outranked the
// button's own class (`.pri { color: var(--onpri) }`, 0,1,0), so an accent button kept its near-white background and
// lost its dark text. A reset that sets colour on elements must sit in :where(...) so every component class wins.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {KiteConnection} from '../components/settings/KiteSection.jsx';
import {kiteTabView} from '../components/settings/model.js';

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
  // T-3380: the Kite card's own rules (an exact copy of its reset and accent colour) went; the scan above is the rule that
  // fixed it for every module, the Kite card included
});

// T-3380: on the rendered card (it was a regex over the model and the JSX)
describe('Kite step 2 when connected (owner 6 Nov: "after login it ask me to login again")', () => {
  const NOW = Date.parse('2026-11-06T10:00:00+05:30');
  const STATUS = {connected: true, hasApiKey: true, hasAccessToken: true, tokenExpired: false};
  const draw = (state, status) => renderToStaticMarkup(createElement(KiteConnection, {state, status, redirect: {url: 'http://localhost:3000/kite-callback'}}));

  it('says it is done until the expiry and labels the re-login as only for a logout, quietly', () => {
    const state = kiteTabView({item: {state: 'connected'}, status: STATUS, now: NOW});
    expect(state).toMatchObject({code: 'CONNECTED', login: 'Log in again if logged out', primary: false});
    const html = draw(state, STATUS);
    expect(html).toMatch(new RegExp(`data-testid="kite-step2-done">Done · valid until ${state.validUntil}<`));
    expect(html).toMatch(/<a [^>]*data-emphasis="secondary" href="\/api\/kite\/login"[^>]*>Log in again if logged out<\/a>/);
  });
  it('a session that has ended is not called done: the login is the primary action', () => {
    const ended = {...STATUS, connected: false, hasAccessToken: false, tokenExpired: true};
    const html = draw(kiteTabView({item: {state: 'expired'}, status: ended, now: NOW}), ended);
    expect(html).not.toContain('data-testid="kite-step2-done"');
    expect(html).toMatch(/<a [^>]*data-emphasis="primary" href="\/api\/kite\/login"/);
  });
});
