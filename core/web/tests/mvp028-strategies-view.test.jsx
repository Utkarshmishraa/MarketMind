// MVP 028 (owner 11 Nov 2026): System › Strategies, one prepared read (useSystemView('strategies')). Fails on the old
// code: there was no Strategies tab and no view showed the scenarios, their switches and maturity, the lane's decisions
// by scenario, the collector's coverage gaps, the regime's last change or the research results together.
// Behaviour only (no pixels), on the SIMULATED body of tests/fixtures/mvp028-strategy-status.json:
//   * "No opportunity" and "Data failure" lead the page in the service's words, data failure as act now;
//   * every scenario with its switch, maturity, version and settings hash (in the drawer), live rules first;
//   * the coverage gaps, the regime's last change, the open alerts against the lane's cap, the research results labelled
//     "post-initial-tuning comparison — not independent validation";
//   * a block the service could not read says "could not be read" with its reason, the others still show;
//   * no internal codes on screen; every glance row's own text stays short.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {codesOnScreen, viewOf} from './support/system-view';
import {LAYOUT} from '../lib/ui-layout.js';
import BODY from './fixtures/mvp028-strategy-status.json';
import {strategyCards, strategyKpis} from '../components/system/strategies-model';

const F = vi.hoisted(() => ({view: null}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({kpis = [], cards = [], top}) => <div>{top}{kpis.map(k => <i key={k.id} data-kpi={k.id}>{k.value ?? ''}|{k.reason || ''}</i>)}
    {cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency}><h2>{c.title}</h2>{c.body}</article>)}</div>,
}));

const html = async () => {
  const V = (await import('../components/system/SetupView.jsx')).default;   // T-3409: Strategies joined System › Settings
  return renderWithQuery(<V />);
};
const cardIds = out => [...out.matchAll(/data-card="([^"]+)" data-urgency="([^"]+)"/g)].map(m => `${m[1]}:${m[2]}`);

describe('MVP 028 System › Strategies', () => {
  it('a quiet session says no opportunity, with the scenarios, coverage gaps, regime change and research label', async () => {
    F.view = viewOf({strategies: BODY});
    const out = await html();
    expect(out).toContain('data-kpi="verdict">No opportunity|');
    // T-3409: on Setup the subscription share is the Collector card's row (its strip keeps six tiles)
    expect(out).not.toContain('data-kpi="coverage"');
    expect(out).toMatch(/data-glance="updated"[\s\S]*?4,300 of 5,000/);
    expect(out).toContain('data-kpi="regime">Uptrend|');
    expect(out).toContain('Collector and coverage');
    expect(out).toMatch(/BANKNIFTY 26 Nov options[\s\S]*?300 not watched/);
    expect(out).toContain('Sideways → Uptrend');
    // UI refinement ST2 / ST7: the registry's label and run ids in words
    expect(out).toContain('Checked after tuning, not independently');
    expect(out).toContain('Lane regime router');
    expect(out).toContain('746 trades');
    expect(out).toMatch(/data-glance="B1"[\s\S]*?On · 0 alerts/);
    expect(out).toMatch(/data-glance="B2"[\s\S]*?Off/);
    expect(out).toContain('0 · 0 of 3 slots held');   // T-3894: the lane's cap as served, never a hard-coded "no cap"
    expect(out).not.toContain('no cap');
    expect(codesOnScreen(out)).toEqual([]);
  });

  it('a data failure leads as act now in the service’s words, never a quiet market', async () => {
    const failed = {...BODY, verdict: {word: 'Data failure', tone: 'act', kind: 'data', alerts: 0, refusals: 4, data_refusals: 3,
      text: 'collector: no Kite connection is open'}, collector: {...BODY.collector, word: 'Data failure', tone: 'act'}};
    F.view = viewOf({strategies: failed});
    const out = await html();
    expect(cardIds(out)[0]).toBe('strategy-now:act');
    expect(out).toContain('data-kpi="verdict">Data failure|');
    expect(out).toContain('data-kpi="refused">4|');
    expect(out).not.toContain('No opportunity');
  });

  it('a block that could not be read says so with its reason; the others still show', async () => {
    F.view = viewOf({strategies: {...BODY, performance: {status: 'unavailable', label: BODY.performance.label,
      reason: 'The research registry could not be read: FileNotFoundError: no research registry at /x on this service'},
    collector: {status: 'unavailable', reason: 'The collector could not be read: it did not answer (ConnectError)'}}});
    const out = await html();
    expect(out).toContain('The research registry could not be read: FileNotFoundError');
    expect(out).toContain('The collector could not be read: it did not answer (ConnectError)');
    expect(out).toMatch(/data-card="strategy-collector"[\s\S]*?The collector could not be read/);
    expect(out).toContain('Scenarios');
    expect(out).toContain('Checked after tuning, not independently');   // the label stays, in words
  });

  it('the whole read failing is said, never an empty page that looks quiet', async () => {
    F.view = viewOf({strategies: {failed: 'TimeoutError: build took over 60 s'}});
    const out = await html();
    expect(out).toContain('The strategies could not be read: TimeoutError: build took over 60 s');
    expect(out).toMatch(/data-kpi="verdict">\|TimeoutError/);
    F.view = viewOf({}, {pending: true});
    expect(await html()).toContain('Reading the strategies');
  });

  it('every glance row’s own text stays within the glance words; the scenario facts are in its drawer sentence', () => {
    const words = s => String(s ?? '').split(/\s+/).filter(w => /[\p{L}\p{N}]/u.test(w)).length;
    const cards = strategyCards(BODY);
    for (const c of cards) {
      for (const r of c.rows) {
        expect(words(r.label), `${c.id} ${r.key} label`).toBeLessThanOrEqual(LAYOUT.glanceWords);
        expect(words(r.value), `${c.id} ${r.key} value`).toBeLessThanOrEqual(LAYOUT.glanceWords);
      }
    }
    const b1 = cards.find(c => c.id === 'scenarios').rows.find(r => r.key === 'B1');
    expect(b1.sentence).toContain('Approved');
    expect(b1.sentence).toContain('version 1');
    expect(b1.sentence).not.toContain('9b1c2d3e4f50');   // UI refinement ST1: the settings hash is the drawer's
    expect(b1.sentence).toContain('top reasons: setup did not qualify 2');
    expect(strategyKpis(null, {loading: true}).every(k => k.loading)).toBe(true);
  });

  it('T-3579: the collector card shows today’s rotating window only when one runs', () => {
    const row = body => strategyCards(body).find(c => c.id === 'collector').rows.find(r => r.key === 'rotation');
    expect(row(BODY)).toBeUndefined();
    const rotation = {today: 435, pool: 30000, subscribed: 430, seen: 400, never_rotated: 29000, cycle_sessions: 69};
    const r = row({...BODY, collector: {...BODY.collector, coverage: {...BODY.collector.coverage, rotation}}});
    expect(r.label).toBe('Rotating today');
    expect(r.sentence).toContain('430 subscribed, 400 updated');
    expect(r.sentence).toContain('about 69 sessions');
  });

  it('the collector card shows late ticks: the total and the top symbols in one short line', () => {
    const row = body => strategyCards(body).find(c => c.id === 'collector').rows.find(r => r.key === 'late');
    expect(row(BODY)).toBeUndefined();   // an older collector does not report them: no row
    const top = Array.from({length: 10}, (_, i) => ({symbol: `BAJAJFINSV${i}`, count: 1200 - i}));
    const r = row({...BODY, collector: {...BODY.collector, late_ticks: {total: 15000, top}}});
    expect([r.label, r.value]).toEqual(['Late ticks', '15,000']);
    expect(r.sentence.startsWith('After the bar closed: BAJAJFINSV0 1,200, BAJAJFINSV1 1,199')).toBe(true);
    expect(r.sentence.length).toBeLessThan(100);
    expect(r.sentence).toMatch(/\+\d more$/);
    const none = row({...BODY, collector: {...BODY.collector, late_ticks: {total: 0, top: []}}});
    expect([none.value, none.sentence]).toEqual(['0', 'No tick came after its bar closed']);
  });

  it('T-3710: after the close the collector card counts what was updated today and nothing watches; gaps name their group', () => {
    const closed = {...BODY, phase: 'closed', collector: {...BODY.collector, ws: 'idle',
      coverage: {...BODY.collector.coverage, subscribed: 0, not_subscribed: 5000, received: 4300, pct: 0}}};
    const card = strategyCards(closed).find(c => c.id === 'collector');
    const updated = card.rows.find(r => r.key === 'updated');
    expect([updated.label, updated.value, updated.level]).toEqual(['Updated today', '4,300 of 5,000', 'info']);
    expect(card.rows.some(r => r.label === 'Subscribed' || r.label === 'Gap')).toBe(false);
    expect(card.rows.filter(r => r.level !== 'info')).toEqual([]);
    expect(card.rows.find(r => r.key === 'gap-0')).toMatchObject({label: 'BANKNIFTY 26 Nov options', value: '300 contracts not watched'});
    const live = strategyCards(BODY).find(c => c.id === 'collector');
    expect(live.rows.find(r => r.key === 'gap-0').level).toBe('watch');   // in session a gap still watches
  });

  it('T-3894: the cap, the slots held and the alerts it refused come from the read; "no cap" only when the lane has none', () => {
    const cardOf = capacity => strategyCards({...BODY, capacity: {...BODY.capacity, ...capacity}}).find(c => c.id === 'capacity');
    const row = (card, key) => card.rows.find(r => r.key === key);
    // the live case of 17 Nov: 3 slots of 3 held, alerts refused
    const full = cardOf({open: 4, cap: 3, cap_known: true, cap_refusals: 2, open_rows: [{text: 'INFY · option lane', session: '2026-11-17'}],
      slots: {taken: 3, of: 3, rows: [{side: 'CE', words: 'INFY, TCS calls', alerts: 2}, {side: 'PE', words: 'SBIN puts', alerts: 1}, {side: 'CE', words: 'LT calls', alerts: 1}]},
      cap_text: 'at most 3 stock alerts open at once: 3 of 3 slots held now, 2 refused by the cap this session'});
    expect([row(full, 'open').value, row(full, 'open').level]).toEqual(['4 · 3 of 3 slots held', 'watch']);
    expect(row(full, 'open').sentence).toContain('INFY, TCS calls; SBIN puts; LT calls');
    expect([row(full, 'cap-refused').value, row(full, 'cap-refused').level]).toEqual(['2 this session', 'watch']);
    expect(full.urgency).toBe('watch');
    // room left, nothing refused
    const room = cardOf({open: 1, cap: 3, cap_known: true, cap_refusals: 0, slots: {taken: 1, of: 3, rows: [{side: 'CE', words: 'INFY calls', alerts: 1}]}});
    expect([row(room, 'open').value, row(room, 'open').level, room.urgency]).toEqual(['1 · 1 of 3 slots held', 'info', 'info']);
    expect([row(room, 'cap-refused').value, row(room, 'cap-refused').level]).toEqual(['0 this session', 'info']);
    // the lane really has no cap: the service read the setting and says so
    const none = cardOf({cap: null, cap_known: true, slots: null, cap_refusals: 0, cap_text: 'no open-alert cap is set for the lane'});
    expect(row(none, 'open').value).toBe('0 · no cap');
    // the setting could not be read, or an older read carries no answer: never "no cap"
    for (const unread of [{cap: null, cap_known: false, slots: null, cap_refusals: null, cap_text: 'the lane’s open-alert cap could not be read: settings file missing'},
      {cap: null, cap_known: undefined, slots: undefined, cap_refusals: undefined}]) {
      const card = cardOf(unread);
      expect([row(card, 'open').value, row(card, 'open').level]).toEqual(['0 · cap not read', 'watch']);
      expect(row(card, 'cap-refused')).toBeUndefined();
    }
  });

  it('T-3699: capacity names each scenario and its most used index and side, never a code or a sum', () => {
    const budgets = [
      {id: 'S3', name: 'Bearish breakdown after consolidation', limit: 2, full: true,
        most: {root: 'MIDCPNIFTY', side: 'PE', words: 'MIDCPNIFTY puts', used: 2, full: true},
        by: [{root: 'MIDCPNIFTY', side: 'PE', words: 'MIDCPNIFTY puts', used: 2, full: true}, {root: 'NIFTY', side: 'PE', words: 'NIFTY puts', used: 1, full: false}]},
      {id: 'S1', name: 'Bearish trend day', limit: 2, full: false, most: null, by: []}];
    const card = strategyCards({...BODY, capacity: {...BODY.capacity, budgets}}).find(c => c.id === 'capacity');
    const [s3, s1] = card.rows.filter(r => r.key.startsWith('budget-'));
    expect([s3.label, s3.value, s3.level]).toEqual(['Bearish breakdown', 'MIDCPNIFTY puts 2 of 2', 'watch']);   // the one display-name map
    expect(s3.sentence).toContain('MIDCPNIFTY puts 2, NIFTY puts 1');
    expect([s1.label, s1.value, s1.level]).toEqual(['Bearish trend day', '0 of 2 each', 'info']);
    expect(card.rows.map(r => `${r.label} ${r.value}`).join(' ')).not.toMatch(/\bS[0-9]\w*\b|3 of 2/);
  });
});
