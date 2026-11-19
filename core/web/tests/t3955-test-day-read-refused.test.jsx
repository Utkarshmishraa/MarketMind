// T-3955 (live 17 Nov 2026, Research › Test in session): the read of past runs was refused (403) and the page then said
// 'No day tested yet' (an empty-history claim from a read that did not answer) and printed 'Test a day unavailable: Test
// a day unavailable: MARKET_SESSION_LIVE. TEST data is off...' (the lead-in twice, a raw code). Web part: a refused
// read says the runs could not be read and why, once, in words. Fails on the old code: the card took an empty list as
// "no day tested" and the message kept the server's lead-in and code. (The service still refuses the read in session:
// that part is the ideas service's.)
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/research', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
const {recordedDaysCard, runsReadWords, testDayLine} = await import('../components/backtesting/BacktestTestDayRuns.jsx');
const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
const {REVIEW} = await import('../lib/desk-shared');

const REFUSED = new Error('Test a day unavailable: MARKET_SESSION_LIVE. TEST data is off while the market session is live (pre-open to the F&O close).');

describe('T-3955 a refused read of past runs', () => {
  it('says why once, without the reason code', () => {
    const words = runsReadWords(REFUSED);
    expect(words).toBe('Test a day is not available while the market is open');   // 19 Nov: the one plain sentence of the live-session refusal
    const line = testDayLine(words);
    expect(line).toBe('Test a day is not available while the market is open');   // once: no second 'Test a day unavailable' lead-in
    expect(line).not.toMatch(/MARKET_SESSION_LIVE|[A-Z]{3,}_[A-Z]{3,}/);
    const doubled = new Error('Test a day unavailable: Test a day unavailable: MARKET_SESSION_LIVE. TEST data is off while the market session is live.');
    expect(testDayLine(runsReadWords(doubled))).toBe('Test a day is not available while the market is open');   // the live card's own text
    expect(testDayLine('timed out')).toBe(REVIEW.TEST_DAY_TEXT.unavailable('timed out'));
  });

  it('a read with no words still says something plain; a plain reason is kept whole', () => {
    expect(runsReadWords(new Error(''))).toBe('the service did not answer');
    expect(runsReadWords(null)).toBe('the service did not answer');
    expect(runsReadWords(new Error('timed out'))).toBe('timed out');
    expect(runsReadWords(new Error('HTTP 502'))).toBe('HTTP 502');
  });

  it('the Recorded days card says the runs could not be read, never that no day was tested', () => {
    const card = recordedDaysCard([], 'TEST', {}, null, REFUSED);
    expect(card.state).toBe('na');
    expect(card.reason).toBe('Could not read past runs: Test a day is not available while the market is open');
    expect(card.body).toBeUndefined();
    expect(JSON.stringify(card)).not.toMatch(/No day tested yet/);
  });

  it('a read that answered with no run still says no day was tested; rows already held stay on the card', () => {
    const none = recordedDaysCard([], 'TEST', {});
    expect(renderToStaticMarkup(<DrawerProvider>{none.body}</DrawerProvider>)).toContain('No day tested yet');
    const held = recordedDaysCard([{id: 'r1', session: '2026-11-13', state: 'DONE', text: 'finished'}], 'TEST', {}, null, REFUSED);
    expect(held.state).toBeUndefined();
    expect(renderToStaticMarkup(<DrawerProvider>{held.body}</DrawerProvider>)).toContain('Fri 13 Nov');
  });
});
