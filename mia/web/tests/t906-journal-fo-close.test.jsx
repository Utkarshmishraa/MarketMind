// T-906 (SSOT-06): the manual journal's fill window is the session schedule's trading window, the same span the Trade
// Tracker checks (market_schedule.trading_window). Since the closing auction (3 Aug 2026) F&O trades to 15:40, so an F&O
// exit at 15:31-15:39 is valid; the old journal hard-coded 09:15-15:30 and rejected it. Config is MIA's REAL schedule.
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import ManualTradeJournal, { timeProblem } from '../components/ManualTradeJournal.jsx';
import { inTradingWindow, tradingWindow } from '../lib/trading-window.js';
import { configContext } from './support/config-context.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const { schedule } = configContext();   // the Orchestrator's config/context answer (T-1208)
const CAS_DAY = '2026-10-08', PRE_CAS_DAY = '2026-07-07';

describe('T-906 trading window from the session schedule', () => {
  it('closing-auction era: 09:15-15:40 (F&O close), so 15:35 is a valid F&O exit', () => {
    const w = tradingWindow(schedule, CAS_DAY);
    expect([w.openText, w.closeText]).toEqual(['09:15', '15:40']);
    for (const t of ['09:15', '15:31', '15:35', '15:39', '15:40']) expect(inTradingWindow(t, w)).toBe(true);
    for (const t of ['09:14', '15:41']) expect(inTradingWindow(t, w)).toBe(false);
  });
  it('before 3 Aug 2026 the era closes at 15:30', () => {
    const w = tradingWindow(schedule, PRE_CAS_DAY);
    expect([w.openText, w.closeText]).toEqual(['09:15', '15:30']);
    expect(inTradingWindow('15:35', w)).toBe(false);
  });
  it('no schedule = no window (UNAVAILABLE), never a guessed 15:30', () => {
    expect(tradingWindow(null, CAS_DAY)).toBeNull();
    expect(tradingWindow({eras: []}, CAS_DAY)).toBeNull();
    expect(timeProblem('Exit', null)).toBe('Exit time must be HH:MM IST (session schedule is unavailable; the Trade Tracker checks market hours)');
    expect(timeProblem('Exit', tradingWindow(schedule, CAS_DAY))).toBe('Exit time must be within 09:15-15:40 IST');
  });
});

describe('T-906 ManualTradeJournal reads the window', () => {
  it('the entry and exit time inputs allow the F&O close of the era', () => {
    const html = renderToStaticMarkup(<ManualTradeJournal session={CAS_DAY} kite={false} schedule={schedule} />);
    const inputs = html.match(/<input type="time"[^>]*>/g) || [];
    expect(inputs).toHaveLength(2);
    for (const i of inputs) { expect(i).toContain('min="09:15"'); expect(i).toContain('max="15:40"'); }
  });
  it('the journal source has no session-time literal (the schedule is the one home)', () => {
    const src = readFileSync(path.resolve(here, '../components/ManualTradeJournal.jsx'), 'utf8');
    expect(src).not.toMatch(/['"`=]\s*(?:09:15|15:30|15:40)['"`]/);
    expect(src).not.toMatch(/within 09:15-15:30/);
  });
  it('the Trades page hands the schedule to the journal', () => {
    const read = rel => readFileSync(path.resolve(here, rel), 'utf8');
    expect(read('../app/personal-trades/page.jsx')).toMatch(/const config = await loadConfigContext\(\);/);   // T-1208: schedule included
    expect(read('../components/personal/PersonalTrades.jsx')).toMatch(/<JournalView [^>]*schedule=\{ctx\?\.config\?\.schedule\}/);
    expect(read('../components/personal/JournalView.jsx')).toMatch(/<ManualTradeJournal [^>]*schedule=\{schedule\}/);
  });
});
