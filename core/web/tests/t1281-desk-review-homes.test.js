import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

// T-1281 / T-1923: the approved Desk Review keeps exactly three views, and the transition guide is retired.
const require = createRequire(import.meta.url);
const {SECTIONS, HOMES} = require('../lib/desk-logic/desk-review.js');

describe('Desk Review homes (T-1281)', () => {
  it('names one home for every Review view and nothing else', () => {
    expect(Object.keys(HOMES).sort()).toEqual(SECTIONS.map(s => s.id).sort());
  });

  it('keeps only Today, Why no alert and Alert history in Desk Review', () => {
    expect(SECTIONS.map(section => section.id)).toEqual(['today', 'quiet', 'alerts']);
    expect(Object.keys(HOMES).filter(id => HOMES[id] === 'KEEP').sort()).toEqual(['alerts', 'quiet', 'today']);
  });

  it('keeps each remaining Review view on the Desk', () => {
    expect(Object.values(HOMES)).toEqual(['KEEP', 'KEEP', 'KEEP']);
  });

  it('removes the transition guide and keeps Watching outside Review', () => {
    expect(SECTIONS.some(section => section.title === 'Where things moved')).toBe(false);
    expect(HOMES.watching).toBeUndefined();
  });

  it('uses only the known home kinds', () => {
    for (const h of Object.values(HOMES)) expect(['KEEP', 'DELETE', 'OPEN'].includes(h) || h.startsWith('/')).toBe(true);
  });
});
