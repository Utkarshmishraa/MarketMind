// T-1645: the React Desk reads and writes the Orchestrator only through the app's orchestrator proxy (the prefix every
// other page uses), never through the framed old Desk's same-origin paths (front-door-routes.json desk_frame), so those
// can be deleted with the old Desk. Fails on the old React Desk: its files read `${M.API_BASE}/...` (/api/ideas).
import fs from 'node:fs';
import path from 'node:path';
import {afterEach, beforeEach, describe, expect, it} from 'vitest';
import {deskApi, deskSource, deskUrl} from '@/components/desk/desk-core';
import {DESK_SOURCES} from '@/components/desk/desk-reads';
import {serviceWritePath} from '@/lib/service-write-routes';

const DESK_DIR = path.resolve(__dirname, '../components/desk');

describe('T-1645 React Desk URL rule', () => {
  it('no file under components/desk names the framed Desk path /api/ideas', () => {
    const files = fs.readdirSync(DESK_DIR).filter(f => /\.(jsx?|tsx?|css)$/.test(f));
    expect(files.length).toBeGreaterThan(10);
    const hits = files.filter(f => fs.readFileSync(path.join(DESK_DIR, f), 'utf8').includes('/api/ideas'));
    expect(hits).toEqual([]);
  });

  describe('in the browser', () => {
    beforeEach(() => { globalThis.window = {}; });
    afterEach(() => { delete globalThis.window; });
    it('reads through the orchestrator proxy prefix', () => {
      expect(deskApi('/picks')).toBe('/api/ideas/picks');
      expect(deskApi()).toBe('/api/ideas');
      expect(deskSource('monitor')).toBe(DESK_SOURCES.monitor.url);   // T-2681: the Desk's path is the browser's
      expect(deskUrl('/api/ideas/operations/summary')).toBe('/api/ideas/operations/summary');
    });
    it('writes go to the service-write proxy by the proxy prefix, not the framed Desk rule', () => {
      expect(serviceWritePath('POST', deskApi('/inbox/25100/approve'))).toBe('/api/service-write/ideas/inbox/25100/approve');
      expect(serviceWritePath('GET', deskApi('/picks'))).toBeNull();
    });
  });
});
