import {existsSync, readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

// T-2507 Y: the T-1394 feature inventory (tests/e2e/t1394-feature-inventory.json) is walked by its Playwright spec in the
// nightly full suite only; this checks the file itself on every unit run, so a broken or ambiguous entry is caught the
// day it is written, not at night. Every page has a name, a route and items; every item id is unique and every item has
// exactly one state: present (a selector), absent (its selector must be gone; a retired item also says why) or proven
// by a named spec or unit test (a state the walk cannot reach).
const HERE = path.dirname(fileURLToPath(import.meta.url));
const FILE = path.join(HERE, 'e2e', 't1394-feature-inventory.json');
const INVENTORY = JSON.parse(readFileSync(FILE, 'utf8'));
const items = INVENTORY.pages.flatMap(p => p.items.map(i => ({page: p.page, ...i})));
const stateOf = i => (i.provenBy ? 'proven' : i.retired ? 'retired' : i.absent ? 'absent' : 'present');

describe('T-1394 feature inventory file', () => {
  it('has pages with a name, an app route, a known mock and at least one item', () => {
    expect(INVENTORY.pages.length).toBeGreaterThan(0);
    for (const p of INVENTORY.pages) {
      expect(typeof p.page === 'string' && p.page.trim(), JSON.stringify(p).slice(0, 80)).toBeTruthy();
      expect(p.path, p.page).toMatch(/^\/[a-z0-9-]*(\?[\w=&-]+)?$/);
      expect([undefined, 'board', 'dashboard', 'trades', 'options'], p.page).toContain(p.mock);
      expect(Array.isArray(p.items) && p.items.length, p.page).toBeTruthy();
      for (const s of p.steps || []) expect(Boolean(s.click || s.press), `${p.page} step ${JSON.stringify(s)}`).toBe(true);
    }
  });

  it('every item id is unique on its page; an id on two pages is a move record or the same item on another route', () => {
    const ids = items.map(i => i.id);
    expect(ids.every(id => typeof id === 'string' && /^[A-Z]+[A-Z0-9]*-\d+[a-z]?$/.test(id)), ids.join(' ')).toBe(true);
    const keys = items.map(i => `${i.page} ${i.id}`);
    expect(keys.filter((k, n) => keys.indexOf(k) !== n)).toEqual([]);
    const byId = new Map();
    for (const i of items) byId.set(i.id, [...(byId.get(i.id) || []), i]);
    for (const [id, listed] of byId) {
      if (listed.length < 2) continue;
      const present = listed.filter(i => stateOf(i) === 'present');
      // a move: present at its new home, absent at its old one; else every listing checks the same selector
      const move = present.length === 1 && listed.length === 2 && listed.some(i => i.absent);
      expect(move || new Set(listed.map(i => i.sel)).size === 1, `${id}: ${listed.map(i => `${i.page} (${stateOf(i)})`).join(', ')}`).toBe(true);
    }
  });

  it('every item has a page, a selector or a proving spec, and one consistent state', () => {
    for (const i of items) {
      const where = `${i.id} on ${i.page}`;
      const state = stateOf(i);
      if (state === 'proven') {
        // a browser spec beside the inventory, or (T-2307) a unit test of the client one folder up; it must exist
        expect(i.provenBy, where).toMatch(/^([\w.-]+\.spec\.ts|\.\.\/[\w.-]+\.test\.jsx?)$/);
        expect(existsSync(path.join(HERE, 'e2e', i.provenBy)), `${where}: ${i.provenBy} exists`).toBe(true);
        expect(i.sel, `${where}: a proven item has no selector of its own`).toBeUndefined();
        expect(i.absent, where).toBeUndefined();
        continue;
      }
      expect(typeof i.sel === 'string' && i.sel.trim().length > 0, `${where}: selector`).toBe(true);
      if (state === 'retired') {
        expect(i.absent, `${where}: a retired item must be absent`).toBe(true);
        expect(i.retired.trim().length, `${where}: a retired item says why`).toBeGreaterThan(10);
      }
      if (state === 'absent') expect(i.absent, where).toBe(true);
      if (state === 'present') expect(i.absent, where).toBeUndefined();
    }
    expect(new Set(items.map(stateOf))).toEqual(new Set(['present', 'absent', 'retired', 'proven']));
  });
});
