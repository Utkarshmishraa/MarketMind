// T-1645: the React Desk reads and writes the Orchestrator only through the app's orchestrator proxy (the prefix every
// other page uses), never through the framed old Desk's same-origin paths (front-door-routes.json desk_frame), so those
// can be deleted with the old Desk. Fails on the old React Desk: its files read `${M.API_BASE}/...` (/api/ideas).
import fs from 'node:fs';
import path from 'node:path';
import {afterEach, beforeEach, describe, expect, it} from 'vitest';
import {deskApi, deskUrl} from '@/lib/desk-shared';
import {serviceWritePath} from '@/lib/service-write-routes';
import {DESK_VIEW_PATH, deskRead} from '@/components/desk/desk-view-model';

const DESK_DIR = path.resolve(__dirname, '../components/desk');

describe('T-1645 React Desk URL rule', () => {
  it('no file under components/desk names the framed Desk path /api/ideas', () => {
    const files = fs.readdirSync(DESK_DIR).filter(f => /\.(jsx?|tsx?|css)$/.test(f));
    expect(files.length).toBeGreaterThan(2);
    // T-3266: the Desk's one read is named once (desk-view-model.js DESK_VIEW_PATH) and read through orchestratorBaseUrl
    const hits = files.filter(f => f !== 'desk-view-model.js' && fs.readFileSync(path.join(DESK_DIR, f), 'utf8').includes('/api/ideas'));
    expect(hits).toEqual([]);
    const view = fs.readFileSync(path.join(DESK_DIR, 'DeskView.jsx'), 'utf8');
    // T-3293: the read's path comes from deskRead (the live view, a replayed run or a reviewed session), each the one
    // DESK_VIEW_PATH with its key
    expect(view).toMatch(/\$\{orchestratorBaseUrl\(\)\}\$\{r\.path\}/);
    for (const mode of [{kind: 'live'}, {kind: 'replay', run: 'R1'}, {kind: 'review', day: 'today'}]) {
      expect(deskRead(mode).path.startsWith(DESK_VIEW_PATH)).toBe(true);
    }
  });

  describe('in the browser', () => {
    beforeEach(() => { globalThis.window = {}; });
    afterEach(() => { delete globalThis.window; });
    it('reads through the orchestrator proxy prefix', () => {
      expect(deskApi('/picks')).toBe('/api/ideas/picks');
      expect(deskApi()).toBe('/api/ideas');
      expect(deskUrl('/api/ideas/operations/summary')).toBe('/api/ideas/operations/summary');
    });
    it('writes go to the service-write proxy by the proxy prefix, not the framed Desk rule', () => {
      expect(serviceWritePath('POST', deskApi('/inbox/25100/approve'))).toBe('/api/service-write/ideas/inbox/25100/approve');
      expect(serviceWritePath('GET', deskApi('/picks'))).toBeNull();
    });
  });
});
