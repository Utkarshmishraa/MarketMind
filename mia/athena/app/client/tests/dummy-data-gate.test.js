// 8 Oct 2026 (live-demo rule): one shared client test-mode gate (lib/test-mode.js) from the Orchestrator's /test-mode.
// Market live (or no status): demo-flagged data is withheld with a "no live data yet — reason" text; outside market
// hours it may show, labelled DEMO DATA. Test data only below.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {demoPolicy, testGate, TEST_LABEL} from '../lib/test-mode.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const LIVE = {enabled: true, active: false, available: false, market_live: true, reason: 'MARKET_SESSION_LIVE',
  disabled_reason: 'TEST data is off while the market session is live (pre-open to the F&O close, or an unverified session). It switches on again after the close.'};
const CLOSED = {enabled: true, active: true, available: true, market_live: false, reason: 'ENABLED', disabled_reason: null, label: TEST_LABEL};

describe('testGate', () => {
  it('market live: TEST off, with the reason', () => {
    const g = testGate(LIVE);
    expect(g.available).toBe(false);
    expect(g.marketLive).toBe(true);
    expect(g.reason).toMatch(/market session is live/);
  });
  it('outside market hours: TEST available and labelled', () => {
    const g = testGate(CLOSED);
    expect(g).toMatchObject({available: true, marketLive: false, reason: '', label: TEST_LABEL});
  });
  it('fails closed without a status', () => {
    for (const s of [null, undefined, 'x']) expect(testGate(s).available).toBe(false);
    expect(testGate({enabled: true, active: false}).available).toBe(false);   // "enabled" alone is never enough
  });
});

describe('demoPolicy', () => {
  it('live data is never affected', () => {
    expect(demoPolicy(false, LIVE)).toEqual({show: true, label: '', empty: ''});
    expect(demoPolicy(false, null).show).toBe(true);
  });
  it('demo data during market hours: withheld, honest empty state', () => {
    const p = demoPolicy(true, LIVE);
    expect(p.show).toBe(false);
    expect(p.label).toBe('');
    expect(p.empty).toMatch(/^No live data yet/);
    expect(demoPolicy(true, null).show).toBe(false);
  });
  it('demo data outside market hours: shown and labelled', () => {
    expect(demoPolicy(true, CLOSED)).toEqual({show: true, label: 'DEMO DATA', empty: ''});
  });
});

describe('screens use the shared gate (no ad-hoc demo rendering)', () => {
  const read = rel => fs.readFileSync(path.join(HERE, '..', rel), 'utf8');
  it('Personal trades v2 withholds DEMO positions through demoPolicy', () => {
    const src = read('components/personal-v2/PersonalTradesV2.jsx');
    expect(src).toMatch(/const posData = demoView\.show \? (positions\.data|merged) : null;/);   // merged = positions + live prices (8 Oct)
    expect(src).toMatch(/buildLanes\(\{positions: posData/);
    expect(src).not.toMatch(/buildLanes\(\{positions: positions\.data/);
  });
  it('Market insight v2 renders through demoPolicy', () => {
    expect(read('components/market-insight/v2/MarketInsightV2.jsx')).toMatch(/demoPolicy\(demo, testStatus\)/);
  });
  it('no client component fabricates prices or demo rows', () => {
    const files = [];
    const walk = dir => { for (const e of fs.readdirSync(dir, {withFileTypes: true})) { const p = path.join(dir, e.name);
      if (e.isDirectory()) walk(p); else if (/\.(jsx?|tsx?)$/.test(e.name)) files.push(p); } };
    for (const d of ['app', 'components', 'lib', 'hooks']) walk(path.join(HERE, '..', d));
    const bad = files.filter(f => /\b(MOCK_|DEMO_DATA|SAMPLE_(ROWS|DATA|PRICES)|DUMMY_|FAKE_)\w*\s*=/.test(fs.readFileSync(f, 'utf8')));
    expect(bad).toEqual([]);
  });
});
