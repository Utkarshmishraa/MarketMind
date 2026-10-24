// T-1645: the React Desk reads and writes the Orchestrator only through the app's orchestrator proxy (the prefix every
// other page uses), never through the framed old Desk's same-origin paths (front-door-routes.json desk_frame), so those
// can be deleted with the old Desk. Fails on the old React Desk: its files read `${M.API_BASE}/...` (/api/orchestrator).
import fs from 'node:fs';
import path from 'node:path';
import {afterEach, beforeEach, describe, expect, it} from 'vitest';
import {deskApi, deskSource, deskUrl, M} from '@/components/desk/desk-core';
import {serviceWritePath} from '@/lib/service-write-routes';

const DESK_DIR = path.resolve(__dirname, '../components/desk');

describe('T-1645 React Desk URL rule', () => {
  it('no file under components/desk names the framed Desk path /api/orchestrator', () => {
    const files = fs.readdirSync(DESK_DIR).filter(f => /\.(jsx?|tsx?|css)$/.test(f));
    expect(files.length).toBeGreaterThan(10);
    const hits = files.filter(f => fs.readFileSync(path.join(DESK_DIR, f), 'utf8').includes('/api/orchestrator'));
    expect(hits).toEqual([]);
  });

  describe('in the browser', () => {
    beforeEach(() => { globalThis.window = {}; });
    afterEach(() => { delete globalThis.window; });
    it('reads through the orchestrator proxy prefix', () => {
      expect(deskApi('/picks')).toBe('/mia-backend/orchestrator/api/orchestrator/picks');
      expect(deskApi()).toBe('/mia-backend/orchestrator/api/orchestrator');
      expect(deskSource('monitor')).toBe(`/mia-backend/orchestrator${M.SOURCES.monitor.url}`);
      expect(deskUrl('/api/operations/summary')).toBe('/mia-backend/orchestrator/api/operations/summary');
    });
    it('writes go to the service-write proxy by the proxy prefix, not the framed Desk rule', () => {
      expect(serviceWritePath('POST', deskApi('/inbox/25100/approve'))).toBe('/api/service-write/orchestrator/api/orchestrator/inbox/25100/approve');
      expect(serviceWritePath('GET', deskApi('/picks'))).toBeNull();
    });
  });
});
