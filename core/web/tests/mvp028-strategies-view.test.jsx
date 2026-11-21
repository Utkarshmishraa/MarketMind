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
    expect(out).toMatch(/data-testid="strategy-lead-collector">Capturing everything we need/);
    expect(out).toMatch(/4,500 are streaming now and 4,300 have updated today/);
    expect(out).toContain('data-kpi="regime">Uptrend|');
    expect(out).toContain('Collector and coverage');
    expect(out).toMatch(/data-testid="strategy-lead-now">No idea was alerted today so far: all 3 candidates failed a check/);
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

  // T-4244 (owner 19 Nov 2026: "I don't see any useful information in here and don't understand what those numbers mean"):
  // the Collector and coverage card is ONE verdict sentence and at most five plain facts. Each fails on the old code, which
  // listed "Updated today 0 of 49,762", "Rotating today 435 of 41,494" and one "N contracts not watched" row a group.
  const collectorCard = (over = {}, col = {}) => strategyCards({...BODY, ...over, collector: {...BODY.collector, ...col}}).find(c => c.id === 'collector');
  const factOf = (card, key) => card.facts.find(f => f.key === key);
  const closedCol = {ws: 'idle', coverage: {intended: 49762, subscribed: 0, received: 0, not_subscribed: 49762, pct: 0, gap_groups: 1386, planned: 8700,
    by_kind: {options: 49086, futures: 676}, not_planned: {wings: 2196, futures: 222, other_options: 38641},
    rotation: {today: 435, pool: 41494, subscribed: 0, seen: 0, never_rotated: 39886, cycle_sessions: 96, oldest_day: '2026-11-14'}},
  gaps: [{label: 'SENSEX 26 Nov options', text: 'SENSEX 26 Nov options: 472 not watched (rotating)', count: 472}],
  stock_bars: {day: '2026-11-19', have: 221, usual: 221, previous: '2026-11-18'}, symbols: {subscribed: 230, ticking: 0, seen: 0, gap_open: 0},
  indexes: {total: 3, judged: true, stored_read: true, rows: ['NIFTY 50', 'Bank NIFTY', 'SENSEX'].map(label => ({label, state: 'not_judged', last_tick: null, last_bar: null, since: null, newest_day: '2026-11-19'}))}};

  it('T-4244: in session a healthy collector says so in one sentence, with at most five facts and each number with its meaning', () => {
    const card = collectorCard();
    expect(card.lead).toBe('Capturing everything we need: every index is recording and every planned contract is streaming.');
    expect(card.facts.length).toBeLessThanOrEqual(5);
    expect(card.facts.map(f => f.key)).toEqual(['indexes', 'stocks', 'options', 'left']);   // this collector reports no late ticks
    expect(factOf(card, 'indexes').text).toBe('All 3 are recording live; the newest tick came at 10:59.');
    expect(factOf(card, 'stocks').text).toContain('229 of 230 streamed instruments');
    expect(factOf(card, 'options').text).toContain('Out of 5,000 listed option and futures contracts we plan to record the 4,500 that matter most');
    expect(factOf(card, 'options').text).toContain('4,500 are streaming now and 4,300 have updated today');
    expect(factOf(card, 'left').text).toContain('500 contracts are left out on purpose: they are far from the price or in later expiries');
    expect(factOf(card, 'left').text).not.toContain('sampled in turn');   // no rotation runs on this collector
    expect(card.rows).toEqual([]);   // no "label · number" rows: the numbers are in the sentences
  });

  it('T-4244: the rotation and the late ticks are explained in words, not as bare numbers', () => {
    const rotation = {today: 435, pool: 30000, subscribed: 430, seen: 400, never_rotated: 29000, cycle_sessions: 69};
    const card = collectorCard({}, {coverage: {...BODY.collector.coverage, rotation}, late_ticks: {total: 15000, top: [{symbol: 'ABB', count: 1200}]}});
    expect(factOf(card, 'left').text).toContain('sampled in turn: 435 of 30,000 each session, the ones read longest ago first (29,000 never yet), so each is read about once every 69 sessions');
    expect(factOf(card, 'left').text).toContain('Of today\'s 435, 400 have updated');
    expect(factOf(card, 'late').text).toBe('15,000 ticks reached us after their minute’s bar had closed, so the bar left them out (counted since the collector last started).');
    expect(card.detail.find(r => r.label === 'Late ticks by symbol').value).toBe('ABB 1,200');
    expect(factOf(collectorCard({}, {late_ticks: {total: 0, top: []}}), 'late').text).toContain('None');
  });

  it('T-4244: after the close the last session is told as such: no misleading 0, no per-group "not watched" list', () => {
    const card = collectorCard({phase: 'closed'}, closedCol);
    expect(card.lead).toBe('Market closed. The last session is fully recorded for the indexes and stocks; nothing streams until the next open.');
    expect(factOf(card, 'indexes').text).toBe('All 3 have ticks stored for Thu 19 Nov.');
    expect(factOf(card, 'stocks').text).toBe('221 of 221 have 1-minute bars stored for Thu 19 Nov.');
    const options = factOf(card, 'options').text;
    expect(options).toContain('Out of 49,762 listed option and futures contracts we plan to record the 8,700 that matter most');
    expect(options).toContain('no recorded total is shown');
    expect(options).not.toMatch(/\b0 of 49,762|0 have updated/);
    const left = factOf(card, 'left').text;
    expect(left).toContain('41,062 contracts are left out on purpose');
    expect(left).toContain('435 of 41,494 each session');
    expect(left).toContain('about once every 96 sessions');
    expect(left).not.toContain('Of today');   // nothing updates off the session
    const all = [card.lead, ...card.facts.map(f => f.text), ...card.detail.map(r => `${r.label} ${r.value}`)].join(' ');
    expect(all).not.toContain('SENSEX 26 Nov options');   // the group list is a live-only detail
    expect(all).not.toMatch(/\d{4}-\d{2}-\d{2}/);
    expect(codesOnScreen(all)).toEqual([]);
    expect(card.urgency).toBe('info');
  });

  it('T-4244: a missing index, minute bars or streaming contracts lead the sentence and set the urgency', () => {
    const silent = {indexes: {...BODY.collector.indexes, rows: [...BODY.collector.indexes.rows.slice(0, 2),
      {label: 'SENSEX', state: 'silent', last_tick: '11:14:02', last_bar: '11:13', since: '11:14', newest_day: '2026-11-06'}]}};
    const card = collectorCard({}, silent);
    expect(card.lead).toBe('Not capturing everything we need: SENSEX is not recording properly.');
    expect(factOf(card, 'indexes').text).toContain('2 of 3 are recording. SENSEX has had no ticks since 11:14.');
    expect(card.urgency).toBe('act');
    const short = collectorCard({}, {coverage: {...BODY.collector.coverage, subscribed: 3000}});
    expect(short.lead).toContain('1,500 of the 4,500 planned contracts are not streaming');
    expect(short.urgency).toBe('watch');
    const bars = collectorCard({phase: 'closed'}, {...closedCol, stock_bars: {day: '2026-11-19', have: 216, usual: 221, previous: '2026-11-18'}});
    expect(bars.lead).toBe('The last session is not fully recorded: 5 stocks have no minute bars for Thu 19 Nov.');
    expect(bars.urgency).toBe('watch');
    // T-4305 (live review 20 Nov 2026: '751 of 717'): more stocks than the session before is said as more, never "751 of 717"
    const more = collectorCard({phase: 'closed'}, {...closedCol, stock_bars: {day: '2026-11-19', have: 751, usual: 717, previous: '2026-11-18'}});
    expect(factOf(more, 'stocks').text).toBe('751 have 1-minute bars stored for Thu 19 Nov, 34 more than the 717 the session before.');
    const old =collectorCard({phase: 'closed'}, {...closedCol, indexes: {...closedCol.indexes, rows: closedCol.indexes.rows.map((r, i) => (i ? r : {...r, newest_day: '2026-11-18'}))}});
    expect(factOf(old, 'indexes').text).toBe('2 of 3 have ticks stored for Thu 19 Nov; NIFTY 50 has not.');
    expect(old.urgency).toBe('watch');
  });

  it('T-4244: a collector that is resting says so and still names the indexes stored', () => {
    const card = collectorCard({phase: 'closed'}, {word: 'Resting', text: 'Collector resting until the morning start', coverage: null, gaps: [], stock_bars: null, late_ticks: null,
      indexes: closedCol.indexes});
    expect(card.lead).toBe('The collector is resting. Collector resting until the morning start');
    expect(factOf(card, 'indexes').text).toBe('All 3 have ticks stored for Thu 19 Nov.');
  });

  it('T-4260: off-session, before the background ask has answered, the collector is being read, never "fully recorded"', () => {
    const card = collectorCard({phase: 'closed'}, {word: 'Being read', text: 'Collector state is being read in the background (it is not waited for while the market is closed)',
      coverage: null, gaps: [], stock_bars: null, late_ticks: null, indexes: closedCol.indexes});
    expect(card.lead).toBe("The state of the collector is being read. Collector state is being read in the background (it is not waited for while the market is closed)");
    expect(card.urgency).toBe('info');
  });

  // T-4244: the Lane now card: ONE verdict sentence, why ideas were not alerted with counts and shares of ALL candidates, the
  // lane's own limits, the usual count and the biggest blocker. Fails on the old code: five bare "reason  count" rows.
  const laneOf = (lane, over = {}) => strategyCards({...BODY, ...over, lane: {...BODY.lane, ...lane}}).find(c => c.id === 'now');
  const OWNER_DAY = {status: 'ok', session: '2026-11-19', candidates: 413, alerts: 0, retrying: 0, refused: 413,
    reasons: [{key: 'qualification', text: 'setup did not qualify', count: 149, pct: 36}, {key: 'spread', text: 'spread too wide', count: 115, pct: 28},
      {key: 'oi', text: 'open interest too low', count: 79, pct: 19}, {key: 'price', text: 'could not read the quote', count: 70, pct: 17}],
    usual: {sessions: 5, alerts: 2.0, low: 0, high: 6, candidates: 40},
    limits: {max_half_spread_pct: 1.5, min_oi_lots: 500, min_volume_lots: 0, quote_max_age_s: 20, min_minutes_left: 15, max_open_alerts: 3}};

  it('T-4244: the lane card tells why ideas were not alerted: counts, shares of all candidates and the stated limits', () => {
    const card = laneOf(OWNER_DAY, {phase: 'closed', session: '2026-11-19', session_is_today: true, verdict: {word: 'Market closed', tone: 'info', kind: 'closed', alerts: 0, refusals: 413, data_refusals: 70, text: 'x'}});
    expect(card.lead).toBe('Market closed. No idea was alerted today (market closed): all 413 candidates failed a check; the biggest blocker was “setup did not qualify”.');
    expect(card.facts.map(f => `${f.label} ${f.text}`)).toEqual([
      'Of 413 candidates today (market closed) 0 alerted (usually 2 a session; 0 to 6 over the last 5 sessions).',
      '149 (36 %) did not meet the setup rule.',
      '115 (28 %) had too wide a spread to trade (half the bid-ask spread was above 1.5 % of the price).',
      '79 (19 %) had too little open interest (below 500 lots).',
      '70 (17 %) had no readable quote when the signal came (none newer than 20 s).',
      'Biggest blocker “setup did not qualify”, 149 of 413. It would change if the price action meets a strategy’s setup rule; this is the filter working, not a fault.']);
    const detail = card.detail.map(r => `${r.label}: ${r.value}`).join(' | ');
    expect(detail).toContain('Spread limit: half the bid-ask spread at most 1.5 % of the price');
    expect(detail).toContain('Open interest limit: at least 500 lots');
    expect(detail).not.toContain('Volume limit');   // a limit of 0 is "not judged": never quoted
    expect(card.rows).toEqual([]);
  });

  it('T-4244: alerts, the last session label, the open-alert cap and folded reasons', () => {
    const lastSession = laneOf({...OWNER_DAY, alerts: 13, refused: 400, candidates: 413}, {phase: 'closed', session: '2026-11-18', session_is_today: false});
    expect(lastSession.lead).toBe('Market closed. 13 ideas were alerted Wed 18 Nov (the last session); 400 other candidates were checked and not alerted.');
    const inSession = laneOf({...OWNER_DAY, alerts: 1, refused: 412});
    expect(inSession.lead).toBe('1 idea was alerted today so far; 412 other candidates were checked and not alerted.');
    const capped = laneOf({...OWNER_DAY, reasons: [{key: 'open_cap', text: 'the open-alert cap was full', count: 61, pct: 15}]});
    expect(capped.facts.find(f => f.key === 'why-open_cap').text).toBe('were held back because the open-alert cap was full (at most 3 stock alerts open at once).');
    expect(capped.facts.find(f => f.key === 'blocker').text).toContain('an open alert reaches a target or closes and frees a slot');
    const many = laneOf({...OWNER_DAY, reasons: ['qualification', 'spread', 'oi', 'price', 'time', 'depth'].map((key, i) => ({key, text: key, count: 60 - i, pct: 14}))});
    expect(many.facts.filter(f => f.key.startsWith('why-')).map(f => f.key)).toEqual(['why-qualification', 'why-spread', 'why-oi', 'why-price', 'why-more']);
    expect(many.facts.find(f => f.key === 'why-more').text).toBe('stopped for 2 other reasons (all in the detail).');
  });

  it('T-4244: a limit the service did not serve is never invented; a data failure and an unread lane say so', () => {
    const none = laneOf({...OWNER_DAY, limits: null});
    expect(none.facts.find(f => f.key === 'why-spread').text).toBe('had too wide a spread to trade.');
    expect(none.facts.find(f => f.key === 'why-oi').text).toBe('had too little open interest.');
    const failed = laneOf({}, {verdict: {word: 'Data failure', tone: 'act', kind: 'data', text: 'collector: no Kite connection is open'}});
    expect(failed.lead).toBe('Data failure: collector: no Kite connection is open.');
    expect(failed.urgency).toBe('act');
    const unread = strategyCards({...BODY, lane: {status: 'unavailable', reason: 'The lane’s decisions could not be read: OperationalError: locked'}}).find(c => c.id === 'now');
    expect([unread.state, unread.reason]).toEqual(['na', 'The lane’s decisions could not be read: OperationalError: locked']);
    expect(strategyCards({...BODY, lane: {...BODY.lane, candidates: 0, reasons: [], refused: 0}}).find(c => c.id === 'now').lead).toBe('The lane has judged no candidate today so far.');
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
