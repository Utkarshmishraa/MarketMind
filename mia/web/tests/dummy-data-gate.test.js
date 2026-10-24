// Runtime screens never render simulated/demo data; test fixtures stay in test-only code.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {demoPolicy} from '../lib/test-mode.js';
import F from '../../orchestrator/dashboard/desk-format.js';

// T-1607: ONE test-mode gate for both Desks and every page; lib/test-mode.js has none of its own. T-1724: it lives in
// fmt-core.js; desk-format.js re-exports it
const {testGate, TEST_LABEL} = F;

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
  it('demo data is always withheld, including when the market is closed', () => {
    const p = demoPolicy(true, LIVE);
    expect(p.show).toBe(false);
    expect(p.label).toBe('');
    expect(p.empty).toMatch(/^No live data:/);
    expect(demoPolicy(true, null).show).toBe(false);
  });
  it('closed-session test-mode availability cannot re-enable simulated data', () => {
    expect(demoPolicy(true, CLOSED)).toEqual({show: false, label: '',
      empty: 'No live data: the source returned simulated data, which is disabled in the application.'});
  });
});

describe('screens use the shared gate (no ad-hoc demo rendering)', () => {
  const read = rel => fs.readFileSync(path.join(HERE, '..', rel), 'utf8');
  it('one gate: lib/test-mode.js defines none; useTestMode reads fmt-core.js testGate, desk-format.js has no copy', () => {
    expect(read('lib/test-mode.js')).not.toMatch(/function testGate|TEST_LABEL/);
    expect(read('hooks/useTestMode.js')).toMatch(/fmtCore\.testGate\(status\)/);
    expect(read('../orchestrator/dashboard/desk-format.js')).not.toMatch(/function testGate|const TEST_LABEL =/);
    expect(read('components/desk/useDeskTest.js')).not.toMatch(/testGate\(/);
  });
  it('Personal trades v2 withholds DEMO positions through demoPolicy', () => {
    // T-1227: the page's mapper (page-model.js) applies the gate; the container builds lanes only from its posData
    const src = read('components/personal/page-model.js');
    expect(src).toMatch(/const posData = demoView\.show \? mergeLivePrices\(body, live\?\.data \|\| null\) : null;/);   // positions + live prices (8 Oct)
    expect(src).toMatch(/buildLanes\(\{positions: posData/);
    expect(read('components/personal/PersonalTrades.jsx')).toMatch(/personalLanes\(\{posData: base\.posData/);
    expect(src + read('components/personal/PersonalTrades.jsx')).not.toMatch(/buildLanes\(\{positions: positions\.data/);
  });
  it('Market insight v2 renders through demoPolicy', () => {
    expect(read('components/market-insight/screen-model.js')).toMatch(/demoPolicy\(demo, testStatus\)/);   // T-1227: the screen's mapper
    expect(read('components/market-insight/InsightScreen.jsx')).toMatch(/insightScreenModel\(\{ data, symbol, testStatus \}\)/);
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
