// Owner reports 19 Nov 2026, 19:08 and 19:31 IST, market closed since 15:30: "plan exit alert is ringing even now", and a Critical
// line "BAJAJFINSV DEC 1880 CE · Still holding after your plan ended ... 3 h 20 min". Root cause: the spoken repeat (REPEAT_MS,
// REPEAT_MAX), the first sound, the Critical styling, the announcement and the age counter never asked whether the market was open.
// Now they follow the web's one session check (lib/trading-window marketSession over the served session schedule, on the clock):
// a trade alert sounds and repeats only while the market is open; once it is closed the alert is a calm row in the panel (no flash,
// no sound, no counter, no Chrome notice); system health alerts still sound and stay critical (owner 17 Nov); a state not known yet
// calms nothing and sounds nothing; a reload never replays. Fixed clock and the real session schedule; no real audio, no sleeps.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {
  REPEAT_MAX, REPEAT_MS, dueRepeat, drainVoice, noteRepeat, repeatsInMarket, soundsInMarket, splitByMarket,
} from '../components/alerts-global/alert-voice';
import {FIRED_KEY, bannerItems, bannerLine, evaluate, readDaySet, soundsToPlay, writeDaySet} from '../components/alerts-global/model';
import {chromePlan} from '../components/alerts-global/chrome-notify';
import {afterCloseText, calmAfterClose, marketState} from '../components/alerts-global/alert-session';
import {alertBox} from '../components/alerts-global/alert-box';
import {AlertRow} from '../components/alerts-global/AlertBox';
import {railRows} from '../components/alerts-global/surfaces';
import {configContext} from './support/config-context.js';

const {schedule} = configContext();   // the Orchestrator's config/context answer: MIA's real session schedule and calendar
const at = (iso) => Date.parse(iso);
const OPEN_AT = at('2026-11-19T05:00:00Z');     // 10:30 IST, in session
const CLOSE_NEAR = at('2026-11-19T10:09:00Z');  // 15:39 IST, the last minute of the derivatives session
const AFTER = at('2026-11-19T13:38:00Z');       // 19:08 IST, the owner's first report
const planExit = {id: 'pe', event: 'PLAN_EXIT_REACHED', severity: 'critical', tradingsymbol: 'NIFTY26NOV25200CE', at: OPEN_AT, isNew: true, sound: 'siren'};
const stop = {id: 'st', event: 'STOP_HIT', severity: 'critical', tradingsymbol: 'BANKNIFTY26NOV61800PE', at: OPEN_AT, isNew: true, sound: 'siren'};
const down = {id: 'svc', event: 'SERVICE_DOWN', severity: 'critical', service: {service: 'market-data', label: 'Market data'}, at: AFTER, isNew: true, sound: 'siren'};
const trade = (effects, now) => { const m = new Map(); noteRepeat(m, {family: 'trade', effects}, now); return m; };
const rounds = (repeats, from, market, isOpen = () => true) => {
  let n = 0;
  for (let k = 1; k <= REPEAT_MAX + 4; k += 1) if (dueRepeat(repeats, from + k * REPEAT_MS, isOpen, [], market)) n += 1;
  return n;
};

describe('the market state the alerts follow is the served session schedule on the clock', () => {
  it('open in the session (the closing auction and F&O to the close included), closed after it, on a holiday, a weekend, before the open', () => {
    expect(marketState(schedule, OPEN_AT)).toBe('open');
    expect(marketState(schedule, CLOSE_NEAR)).toBe('open');
    expect(marketState(schedule, AFTER)).toBe('closed');
    expect(marketState(schedule, at('2026-11-21T05:00:00Z'))).toBe('closed');    // Saturday
    expect(marketState(schedule, at('2026-11-19T02:30:00Z'))).toBe('closed');    // 08:00 IST
  });
  it('a schedule not read yet is unknown, never closed', () => {
    expect(marketState(null, AFTER)).toBe('unknown');
    expect(marketState(undefined, OPEN_AT)).toBe('unknown');
  });
});

describe('a trade alert repeats only while the market is open', () => {
  it('PLAN_EXIT_REACHED still unacknowledged after the close is never due, at any minute of the evening', () => {
    const repeats = trade([planExit], OPEN_AT);
    for (let k = 0; k < 40; k += 1) expect(dueRepeat(repeats, AFTER + k * REPEAT_MS, () => true, [], 'closed')).toBeNull();
    expect(repeats.has('pe')).toBe(true);   // paused, not lost: it is still the same open alert
  });
  it('inside the session it is due, at most REPEAT_MAX times, for plan exit (reached and overdue), time exit and stop', () => {
    for (const e of [planExit, {...planExit, id: 'po', event: 'PLAN_EXIT_OVERDUE'}, {...planExit, id: 'te', event: 'TIME_EXIT'}, stop]) {
      expect(rounds(trade([e], OPEN_AT), OPEN_AT, 'open'), e.event).toBe(REPEAT_MAX);
    }
  });
  it('STOP_HIT after the close is not due either; an unknown state repeats nothing', () => {
    expect(rounds(trade([stop], OPEN_AT), AFTER, 'closed')).toBe(0);
    expect(rounds(trade([stop], OPEN_AT), OPEN_AT, 'unknown')).toBe(0);
    expect(dueRepeat(trade([stop], OPEN_AT), OPEN_AT + REPEAT_MS, () => true)).toBeNull();   // no state given: not open
  });
  it('repeats resume when the market is open again the same day, and are dropped once the day is over', () => {
    const repeats = trade([planExit], OPEN_AT);
    expect(dueRepeat(repeats, AFTER, () => true, [], 'closed')).toBeNull();
    expect(dueRepeat(repeats, OPEN_AT + 2 * REPEAT_MS, () => true, [], 'open')).not.toBeNull();
    const kept = trade([planExit], OPEN_AT);
    expect(dueRepeat(kept, at('2026-11-20T05:00:00Z'), () => true, [], 'open')).toBeNull();
    expect(kept.size).toBe(0);   // yesterday's alert never rings in tomorrow's session
  });
  it('a system alert (service down, capture loss) still sounds and repeats after the close', () => {
    const repeats = new Map();
    noteRepeat(repeats, {family: 'system', effects: [down]}, AFTER);
    expect(dueRepeat(repeats, AFTER + REPEAT_MS, () => true, [], 'closed').text).toBe('Service down. Market data.');
    expect(dueRepeat(repeats, AFTER + 2 * REPEAT_MS, () => true, [], 'unknown')).not.toBeNull();
  });
});

describe('what may sound: only an open market, or system health', () => {
  it('closed: nothing but system health; open: everything', () => {
    const all = [planExit, stop, down];
    expect(splitByMarket(all, 'closed')).toEqual({ring: [down], wait: []});
    expect(splitByMarket(all, 'open')).toEqual({ring: all, wait: []});
    expect(soundsInMarket({event: 'KITE_LOGIN'}, 'closed')).toBe(true);
    expect(soundsInMarket(planExit, 'closed')).toBe(false);
  });
  it('unknown (schedule not read): a protective trade alert sounds once, system health too; the rest wait for the state', () => {
    const protective = ['STOP_HIT', 'PLAN_EXIT_REACHED', 'PLAN_EXIT_OVERDUE', 'TIME_EXIT', 'EXPIRY_EXIT', 'HARD_TO_EXIT', 'WATCH_LOST', 'MONITORING_FAILED']
      .map((event) => ({id: event, event, severity: 'critical', tradingsymbol: 'NIFTY26NOV25200CE', isNew: true, sound: 'siren'}));
    const info = {id: 'tg', event: 'TARGET_HIT', severity: 'good', tradingsymbol: 'NIFTY26NOV25200CE', isNew: true, sound: 'coins'};
    const readyIdea = {id: 'idea', event: 'READY_VERIFIED', everyEvent: true, verified: true, tradingsymbol: 'NIFTY26NOV25200CE', isNew: true, sound: 'double'};
    expect(splitByMarket([...protective, down, info, readyIdea], 'unknown')).toEqual({ring: [...protective, down], wait: [info, readyIdea]});
    for (const e of protective) expect([e.event, soundsInMarket(e, 'unknown'), repeatsInMarket(e, 'unknown')]).toEqual([e.event, true, false]);   // once, never again
    expect(soundsInMarket(info, 'unknown')).toBe(false);
    expect(soundsInMarket(readyIdea, 'unknown')).toBe(false);
    // once the state is known, closed and open rules apply as before
    expect(splitByMarket(protective, 'closed').ring).toEqual([]);
    expect(splitByMarket(protective, 'open').ring).toEqual(protective);
  });
  it('unknown: a stop stays critical in the banner and the panel (nothing is calmed on a guess)', () => {
    expect(calmAfterClose([stop], 'unknown')[0]).toMatchObject({severity: 'critical', sound: 'siren'});
  });
  it('no Chrome notice for a trade alert while the market is closed, with the reason recorded', () => {
    const plan = chromePlan([planExit, down], AFTER, 86_400_000, {outside: new Set(['pe'])});
    expect(plan.show.map((e) => e.id)).toEqual(['svc']);
    expect(plan.quiet).toEqual([{id: 'pe', reason: 'market closed: listed in the panel only'}]);
  });
});

describe('opening or reloading a tab does not replay a sound', () => {
  const mem = () => { const m = new Map(); return {getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v)}; };
  const queue = () => ({pending: new Map([['pe', {eff: planExit, at: OPEN_AT}]]), rings: new Map()});
  const drain = (q, fired) => {
    const said = [];
    drainVoice(q, {fired, now: OPEN_AT, freshMs: 3_600_000, isAcked: () => false, muted: false, say: (u) => { said.push(u.text); return true; }});
    return said;
  };
  it('said once while the market is open, remembered per day in this browser, silent on every reload after', () => {
    const store = mem();
    const first = readDaySet(store, FIRED_KEY, '2026-11-19');
    expect(drain(queue(), first)).toEqual(['Exit time reached. NIFTY 25200 call.']);
    writeDaySet(store, FIRED_KEY, '2026-11-19', first, new Set(['pe']));
    for (let reload = 0; reload < 3; reload += 1) expect(drain(queue(), readDaySet(store, FIRED_KEY, '2026-11-19'))).toEqual([]);
  });
});

describe('the settings card says it plainly', () => {
  it('plan-exit and stop alerts repeat only while the market is open', async () => {
    const {REPEAT_NOTE} = await import('../components/alerts-global/SoundSettings.jsx');
    expect(REPEAT_NOTE).toBe('Plan-exit and stop alerts repeat only while the market is open.');
    const {SoundSettings} = await import('../components/alerts-global/SoundSettings.jsx');
    expect(renderToStaticMarkup(createElement(SoundSettings))).toContain(REPEAT_NOTE);
    const {UNKNOWN_NOTE} = await import('../components/alerts-global/SoundSettings.jsx');
    expect(UNKNOWN_NOTE).toBe('If the market state cannot be read, a stop or exit alert sounds once.');
    expect(renderToStaticMarkup(createElement(SoundSettings))).toContain(UNKNOWN_NOTE);
  });
});

// ── the banner and the panel (owner, 19:31 IST: "Critical: BAJAJFINSV DEC 1880 CE · Still holding after your plan ended ... 3 h 20 min") ──
describe('after the close a trade alert is a calm row, not a Critical banner with a running counter', () => {
  const RAISED = at('2026-11-19T10:20:00Z');    // 15:50 IST, ten minutes after the close
  const SEEN = at('2026-11-19T14:01:00Z');      // 19:31 IST, the owner's paste
  const held = {position_id: 'P9', key: 'P9', tradingsymbol: 'BAJAJFINSV26DEC1880CE', name: 'BAJAJFINSV DEC 1880 CE', side: 'BUY', avg_price: 70, current_stop: 50, ltp: 64.05, targets: [90]};
  const overdue = {event_id: 'E-OD-1', alert_key: 'E-OD-1', event_type: 'PLAN_EXIT_OVERDUE', position_id: 'P9', tradingsymbol: 'BAJAJFINSV26DEC1880CE', name: 'BAJAJFINSV DEC 1880 CE',
    category: 'PERSONAL_TRADE', tier: 'critical', event_at: new Date(RAISED).toISOString()};
  const monitor = {alerts: [overdue], active: [held]};
  const sentence = 'Open after the close: BAJAJFINSV DEC 1880 CE was held past its plan exit (for your next session).';

  it('the old behaviour (no market state given): a Critical banner line with the counter, a siren, a critical row', () => {
    const {effects} = evaluate({monitor, now: SEEN});
    expect(bannerLine(bannerItems(effects, monitor, SEEN)[0])).toMatch(/3 h .*your decision/);
    expect(soundsToPlay(effects).map((e) => e.id)).toEqual(['E-OD-1']);
    expect(alertBox({monitor, now: SEEN}).items[0]).toMatchObject({tier: 'crit'});
  });
  it('market closed: no banner item (so no announcement, no title flash, no counter), no sound, no Chrome notice', () => {
    const {effects} = evaluate({monitor, now: SEEN, market: marketState(schedule, SEEN)});
    expect(bannerItems(effects, monitor, SEEN)).toEqual([]);
    expect(soundsToPlay(effects)).toEqual([]);
    expect(effects[0]).toMatchObject({severity: 'warn', afterClose: true, text: sentence});
    expect(chromePlan(effects, SEEN, 86_400_000).show).toEqual([]);
  });
  it('the panel lists it calmly: its own sentence, warn tier, not critical, not act-now, no "N h M min"', () => {
    const box = alertBox({monitor, now: SEEN, market: 'closed'});
    const row = box.items.find((i) => i.id === 'E-OD-1');
    expect(row).toMatchObject({tier: 'act', severity: 'warn', afterClose: true, actNow: false, word: 'OPEN AFTER CLOSE', line: sentence});
    expect([box.critical, box.actNow.count]).toEqual([0, 0]);
    const html = renderToStaticMarkup(createElement(AlertRow, {item: railRows([row])[0], now: SEEN, readOnly: true}));
    expect(html).toContain(sentence);
    expect(html).toContain('data-tier="act"');
    expect(html).not.toMatch(/\d+ h \d+ min|your decision|crit/);
  });
  it('while the market is open it is Critical as before, and a state not known yet calms nothing', () => {
    const during = at('2026-11-19T07:00:00Z');   // 12:30 IST
    expect(marketState(schedule, during)).toBe('open');
    for (const market of ['open', 'unknown', undefined]) {
      expect(alertBox({monitor, now: during, market}).items[0], String(market)).toMatchObject({tier: 'crit'});
    }
    expect(alertBox({monitor, now: SEEN, market: 'unknown'}).items[0]).toMatchObject({tier: 'crit'});   // nothing is calmed on a guess
  });
  it('a system health alert stays Critical and sounding after the close; a trade alert goes calm', () => {
    expect(calmAfterClose([down, {...down, id: 'k', event: 'KITE_LOGIN'}], 'closed').map((e) => [e.severity, e.sound])).toEqual([['critical', 'siren'], ['critical', 'siren']]);
    expect(calmAfterClose([planExit, stop], 'closed').map((e) => [e.severity, e.sound, e.afterClose])).toEqual([['warn', null, true], ['warn', null, true]]);
    expect(calmAfterClose([planExit], 'open')[0]).toMatchObject({severity: 'critical', sound: 'siren'});
    expect(afterCloseText(stop)).toBe('Open after the close: Bank NIFTY NOV 61800 PE reached your stop (for your next session).');
  });
});
