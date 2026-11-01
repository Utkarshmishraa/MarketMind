// T-2551 (owner 31 Oct): ONE glossary for the trader's pages (lib/glossary.js), no dead entries, plain words.
//  - every entry's term is still drawn: one of its `seen` words is found in its page's sources (lib/glossary.js itself
//    and the teaching files excluded), and every Options entry is named by a question the page renders (TEACH terms) or a
//    <Term id>, so a deleted question cannot keep its terms alive;
//  - every text is one or two plain sentences without the banned codes, file names or ticket ids;
//  - the old copies (dashboard/teaching.js, personal/teaching.js GLOSSARY, market-insight/teach.js GLOSSARY) are gone.
// Fails on the old code: lib/glossary.js did not exist and the copies held dead terms (Kite cash and lots, Volatility
// context, Data age, the unused question q5) and codes ("PCR and its window", "ATM ±2", "OI concentration (wall)").
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {BANNED_CASED, CAPS_CODE, CAPS_OK} from './support/plain-words-guard';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PAGE_DIRS = {dashboard: ['components/dashboard', 'components/shell', 'lib'], trades: ['components/personal', 'lib'],
  options: ['components/market-insight', 'lib'], desk: ['components/desk', 'lib']};
const NOT_SOURCES = /(^|\/)(glossary\.js|teach\.js|teaching\.js)$/;
function sources(dirs) {
  const out = [];
  const walk = d => {
    for (const e of fs.readdirSync(path.join(ROOT, d), {withFileTypes: true})) {
      const rel = `${d}/${e.name}`;
      if (e.isDirectory()) walk(rel);
      else if (/\.(jsx?|tsx?)$/.test(e.name) && !NOT_SOURCES.test(rel)) out.push(fs.readFileSync(path.join(ROOT, rel), 'utf8'));
    }
  };
  dirs.forEach(walk);
  return out.join('\n');
}

describe('T-2551 the one glossary', () => {
  it('has no dead entry: each term is still drawn on its pages', async () => {
    const {GLOSSARY} = await import('../lib/glossary.js');
    expect(GLOSSARY.length).toBeGreaterThan(20);
    const src = Object.fromEntries(Object.entries(PAGE_DIRS).map(([p, dirs]) => [p, sources(dirs)]));
    const dead = GLOSSARY.filter(g => !g.pages.some(p => g.seen.some(w => src[p].includes(w)))).map(g => g.id);
    expect(dead).toEqual([]);
  });

  it('every Options entry is named by a question the page renders, and every named term exists', async () => {
    const {glossaryFor, glossaryEntry} = await import('../lib/glossary.js');
    const {TEACH} = await import('../components/market-insight/teach.js');
    const {QUESTION_VIEWS} = await import('../components/market-insight/Questions.jsx');
    const shown = Object.keys(TEACH).filter(id => QUESTION_VIEWS[id]);
    expect(shown.sort()).toEqual(Object.keys(TEACH).sort());   // no teaching for a question that is not drawn
    const insight = sources(['components/market-insight']);
    const named = new Set([...shown.flatMap(id => TEACH[id].terms), ...[...insight.matchAll(/<Term id="([\w-]+)"/g)].map(m => m[1])]);
    for (const id of named) expect(glossaryEntry(id), id).toBeTruthy();
    expect(glossaryFor('options').map(g => g.id).filter(id => !named.has(id))).toEqual([]);
  });

  it('says each term in one or two plain sentences, no codes', async () => {
    const {GLOSSARY} = await import('../lib/glossary.js');
    const bad = {};
    for (const g of GLOSSARY) {
      const p = [];
      const n = g.text.split(/(?<=[.!?])\s+(?=[A-Z])/).length;
      if (n > 2) p.push(`${n} sentences`);
      for (const t of [g.term, g.text]) {
        if (BANNED_CASED(t) || /\b(PCR|OI|ATM)\b/.test(t)) p.push(`banned word in "${t}"`);
        const codes = (t.match(CAPS_CODE) || []).filter(w => !CAPS_OK.has(w) || ['ATM', 'PCR'].includes(w));
        if (codes.length) p.push(`code ${codes}`);
        if (/\b[\w-]+\.(ya?ml|json|py|jsx?|tsx?|md)\b|_|\b[DTR]-\d{3,}\b/.test(t)) p.push(`file or ticket in "${t}"`);
      }
      if (p.length) bad[g.id] = p;
    }
    expect(bad).toEqual({});
    expect(new Set(GLOSSARY.map(g => g.id)).size).toBe(GLOSSARY.length);
  });

  it('the old copies are deleted (one source)', async () => {
    expect(fs.existsSync(path.join(ROOT, 'components/dashboard/teaching.js'))).toBe(false);
    expect(Object.keys(await import('../components/personal/teaching.js'))).not.toContain('GLOSSARY');
    expect(Object.keys(await import('../components/market-insight/teach.js'))).not.toContain('GLOSSARY');
  });

  // T-2551 follow-up (1 Nov): the Desk's two copies (its help-sheet list and the local '?' fallback) and the ideas
  // service's served term list are gone; the Desk help sheet draws lib/glossary.js. Old code: M.GLOSSARY, glossaryText
  // and LOCAL_GLOSSARY existed and plain_glossary.py served eight terms nothing read.
  it('the Desk reads the one glossary: no copy in the Desk model or in the ideas service', async () => {
    const {default: M} = await import('../lib/desk-logic/desk-model.js');
    expect(M.GLOSSARY).toBeUndefined();
    expect(M.glossaryText).toBeUndefined();
    const model = fs.readFileSync(path.join(ROOT, 'lib/desk-logic/desk-model.js'), 'utf8');
    expect(model).not.toMatch(/LOCAL_GLOSSARY/);
    const served = fs.readFileSync(path.join(ROOT, '..', 'ideas', 'ideas', 'plain_glossary.py'), 'utf8');
    expect(served).not.toMatch(/^GLOSSARY\s*=|"terms"/m);
    const keys = fs.readFileSync(path.join(ROOT, 'components/desk/DeskKeys.jsx'), 'utf8');
    expect(keys).toMatch(/glossaryFor\('desk'\)/);
    const {glossaryEntry, glossaryFor} = await import('../lib/glossary.js');
    expect(glossaryFor('desk').length).toBeGreaterThan(10);
    // the chip why-lines name glossary entries by id
    const ids = [...model.matchAll(/^\s+(?:'[^']+'|\w+): \['[^\n]*', '[^\n]*', '([\w-]+)'\],$/gm)].map(m => m[1]);
    expect(ids.length).toBeGreaterThan(5);
    for (const id of ids) expect(glossaryEntry(id), id).toBeTruthy();
  });
});
