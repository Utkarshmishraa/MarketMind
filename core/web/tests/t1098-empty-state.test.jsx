// T-1098 (owner 19 Oct: empty and waiting states differ page to page): ONE empty state (components/ui/EmptyState) in three
// plain states (waiting / nothing today / unavailable), its session words from the shell's session/mode answer (never a
// clock literal), and the Trades, Dashboard and Insight call sites drawing it. Fixed session answers; no clock is read.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {EmptySessionContext, EmptyState} from '../components/ui/EmptyState';
import {beforeOpenLine, emptyLine, sessionWords} from '../lib/ui-core/empty-words.js';
import {holdingsKpis} from '../components/portfolio/holdings-template.jsx';
import {extraKpis} from '../components/trades/trades-extras.js';
import {MoversBody, SectorBars} from '../components/dashboard/parts.jsx';
import MultiLine from '../components/market-insight/MultiLine.jsx';

const text = html => html.replace(/<!-- -->/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
const R = node => renderToStaticMarkup(node);
// the shell hands its session/mode answer down to every EmptyState (components/shell/Shell.jsx)
const inShell = (session, node) => R(<EmptySessionContext.Provider value={session}>{node}</EmptySessionContext.Provider>);
const SCHEDULE = {segments: {CM_CAS: {continuous: ['09:15', '15:30']}, FO: {continuous: ['09:15', '15:40']}}};
// session/mode answers (core/orchestrator/session_mode.py shape) at fixed instants
const PRE_OPEN = {mode: 'PRE_OPEN', trading_day: true, as_of: '2026-10-30T09:05:00+05:30', opens_in_seconds: 600, schedule: SCHEDULE};
const EARLY = {mode: 'CLOSED', trading_day: true, as_of: '2026-10-30T07:30:00+05:30', opens_in_seconds: null, schedule: SCHEDULE};
const AFTER_CLOSE = {mode: 'CLOSED', trading_day: true, as_of: '2026-10-30T18:00:00+05:30', schedule: SCHEDULE};
const WEEKEND = {mode: 'CLOSED', trading_day: false, as_of: '2026-10-31T11:00:00+05:30', schedule: SCHEDULE};
const HOLIDAY = {mode: 'HOLIDAY', trading_day: false, as_of: '2026-11-09T11:00:00+05:30'};
const LIVE = {mode: 'LIVE', trading_day: true, as_of: '2026-10-30T11:00:00+05:30', closes_in_seconds: 16000, schedule: SCHEDULE};

describe('the shared empty state: three plain states', () => {
  it('waiting says what it waits for, since when, and pre-open when it is expected', () => {
    const html = R(<EmptyState state="waiting" what="company prices" since="2026-10-30T03:31:00Z" session={PRE_OPEN} />);
    expect(html).toContain('data-testid="empty-state"');
    expect(html).toContain('data-state="waiting"');
    expect(text(html)).toBe('Waiting for company prices since 09:01 · Expected from 09:15');
  });

  it('nothing today is an honest empty, with the session words only when it is about today', () => {
    const today = R(<EmptyState title="No trades closed today" today session={PRE_OPEN} />);
    expect(today).toContain('data-state="none"');
    expect(text(today)).toBe('No trades closed today Market opens at 09:15');
    expect(text(R(<EmptyState title="No strategies saved yet" session={PRE_OPEN} />))).toBe('No strategies saved yet');
  });

  it('unavailable gives the plain reason', () => {
    const html = R(<EmptyState state="unavailable" reason="Kite quotes are not available." session={LIVE} />);
    expect(html).toContain('data-state="unavailable"');
    expect(text(html)).toBe('Not available Kite quotes are not available.');
  });
});

describe('session words come from the session/mode answer, never a clock literal', () => {
  it('reads the open time from the answer (pre-open countdown or the schedule before pre-open)', () => {
    expect(sessionWords(PRE_OPEN)).toEqual({phase: 'before', opensAt: '09:15'});
    expect(sessionWords(EARLY)).toEqual({phase: 'before', opensAt: '09:15'});
    // a special session opens at its own time: the words follow the answer (Muhurat-like 18:00 open)
    expect(sessionWords({...PRE_OPEN, as_of: '2026-11-08T17:50:00+05:30', opens_in_seconds: 600}).opensAt).toBe('18:00');
  });

  it('T-2855/T-2865: a whole-second countdown from a stamp with a fraction still names the 09:15 open, never 09:14', () => {
    const live = {...PRE_OPEN, as_of: '2026-11-05T09:03:20.693+05:30', opens_in_seconds: 699};
    expect(sessionWords(live)).toEqual({phase: 'before', opensAt: '09:15'});
    expect(text(inShell(live, <EmptyState title="No alerts on your trades" today />))).toBe('No alerts on your trades Market opens at 09:15');
    expect(emptyLine({state: 'waiting', what: 'Kite fills', session: live})).toBe('Waiting for Kite fills · Expected from 09:15');
  });

  it('off-market says closed / holiday; in session, unknown or not read yet adds nothing', () => {
    expect(sessionWords(AFTER_CLOSE).phase).toBe('closed');
    expect(sessionWords(WEEKEND).phase).toBe('closed');
    expect(sessionWords(HOLIDAY).phase).toBe('holiday');
    for (const s of [LIVE, {mode: 'UNKNOWN'}, null, undefined]) expect(sessionWords(s)).toEqual({phase: null, opensAt: null});
    expect(text(R(<EmptyState state="waiting" what="Kite fills" session={AFTER_CLOSE} />))).toBe('Waiting for Kite fills Market closed: expected at the next session');
    expect(text(R(<EmptyState state="waiting" what="Kite fills" session={HOLIDAY} />))).toBe('Waiting for Kite fills Exchange holiday: expected at the next session');
    expect(text(R(<EmptyState state="waiting" what="Kite fills" session={LIVE} />))).toBe('Waiting for Kite fills');
    expect(text(R(<EmptyState state="waiting" what="Kite fills" session={null} />))).toBe('Waiting for Kite fills');
  });

  it("defaults to the session answer the shell hands down (none before it is read)", () => {
    expect(text(inShell(PRE_OPEN, <EmptyState state="waiting" what="company prices" />))).toContain('Expected from 09:15');
    expect(text(R(<EmptyState state="waiting" what="company prices" />))).toBe('Waiting for company prices');
    expect(text(inShell(PRE_OPEN, <EmptyState state="waiting" what={<b>NIFTY candles</b>} />))).toBe('Waiting for NIFTY candles Expected from 09:15');
  });

  it('one-line callers get the same words', () => {
    expect(emptyLine({state: 'waiting', what: 'Kite fills', session: PRE_OPEN})).toBe('Waiting for Kite fills · Expected from 09:15');
    expect(emptyLine({state: 'unavailable', title: 'Trade Tracker positions not readable', reason: 'HTTP 503'})).toBe('Trade Tracker positions not readable · HTTP 503');
  });
});

describe('call sites draw the shared state (the page copies are gone)', () => {
  it('Dashboard sectors, movers and news', () => {
    const sectors = inShell(PRE_OPEN, <SectorBars sectors={[]} frozen={null} />);
    expect(text(sectors)).toContain('Waiting for company prices');
    expect(text(sectors)).toContain('Expected from 09:15');
    const movers = R(<MoversBody lists={{rising: [], falling: [], unavailable: null}} basis="prev" onBasis={() => {}} onOpen={() => {}} frozen={null} />);
    expect(movers.match(/data-state="waiting"/g)).toHaveLength(2);
    expect(text(movers)).not.toMatch(/No priced companies/);
    const oneSide = R(<MoversBody lists={{rising: [{symbol: 'ABC', move: 1.2, sector: 'IT'}], falling: [], unavailable: null}} basis="prev" onBasis={() => {}} onOpen={() => {}} frozen={null} />);
    expect(text(oneSide)).toContain('No company falling');
  });


  it('Insight charts', () => {
    expect(text(inShell(EARLY, <MultiLine times={[]} series={[]} label="NIFTY PCR" />))).toBe('Waiting for points for NIFTY PCR Expected from 09:15');
  });
});

// T-2856 (live 5 Nov 09:04: Holdings 'Today ₹0 0.00%' before the open with no empty state): Trades and Holdings say the
// same before-the-open words, the open from the session answer. Old code: holdingsKpis showed Kite's ₹0 day change.
describe('T-2856: one before-the-open state on Trades and Holdings', () => {
  const kite = {valued: [{}], allocation: [{}], total: 100000, pnl: 500, pnlPct: 0.5, dayPct: 0, dayRs: 0, excluded: 0};
  const tile = (session, id) => holdingsKpis({kite, kiteAt: '2026-10-30T09:04:00+05:30', needsLook: 0, showRupees: true, closed: true, session}).find(k => k.id === id);
  it('Holdings Today and Needs a look wait for today with "Expected from 09:15", ', () => {
    expect(beforeOpenLine(PRE_OPEN, 'today’s price moves')).toBe('Waiting for today’s price moves · Expected from 09:15');
    for (const s of [PRE_OPEN, EARLY]) {
      // T-3811 (live 17 Nov: "Today: Not available"): the tile says "Not open", the waiting words are its line
      expect(tile(s, 'today').value).toBe('Not open');
      expect(tile(s, 'today').change).toMatch(/Expected from 09:15$/);
      expect(tile(s, 'needs').value).toBe('Not open');
    }
  });
  it('in session and after the close the day change shows as it is', () => {
    expect(beforeOpenLine(LIVE, 'x')).toBe('');
    expect(tile(LIVE, 'today').value).not.toBeNull();
    expect(tile(AFTER_CLOSE, 'today').value).not.toBeNull();
    expect(tile(null, 'today').value).not.toBeNull();
  });
});

// T-2856 reopened (live 12 Nov 09:08: /trades?tab=holdings Holdings Today only 'Not available' with no Kite holdings read yet; Trades
// Given back 'Not available'). Old code: the before-the-open words waited for a Kite read, and Trades had none.
describe('T-2856: the before-the-open words need no Kite read, and Trades says them too', () => {
  const at0908 = {...PRE_OPEN, as_of: '2026-10-30T09:08:00+05:30', opens_in_seconds: 420};
  it('Holdings Today and Needs a look say the plain reason with "Expected from 09:15" when Kite has not answered', () => {
    for (const kiteReason of [undefined, 'Kite holdings could not be read']) {
      const tiles = holdingsKpis({kite: null, kiteReason, needsLook: null, showRupees: true, closed: true, session: at0908});
      const today = tiles.find(k => k.id === 'today');
      expect(today.loading).toBe(false);
      expect(today.value).toBe('Not open');   // T-3811: a word, not "Not available"
      expect(today.change).toBe('Waiting for today’s price moves · Expected from 09:15');
      expect(tiles.find(k => k.id === 'needs').loading).toBe(false);
    }
  });
  it('Trades Won / lost and Given back wait with the same words before the open, and show as they are in session', () => {
    const notes = {state: 'ok', given_back: 0, best: 0};
    const before = extraKpis({notes, sessionMode: at0908});
    for (const id of ['wonlost', 'givenback']) {
      const t = before.find(k => k.id === id);
      expect(t.value).toBeNull();
      expect(t.reason).toBe('Waiting for today’s trades · Expected from 09:15');
    }
    expect(extraKpis({notes, sessionMode: LIVE}).find(k => k.id === 'givenback').value).not.toBeNull();
    expect(extraKpis({notes: null, sessionMode: null}).find(k => k.id === 'givenback').reason).toBe('Not read yet.');
  });
});
