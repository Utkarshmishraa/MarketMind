import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterExitCard } from '../lib/keep-gains.js';
import AfterExitCard from '../components/desk/AfterExitCard.jsx';

// T-993 (owner 17 Oct 2026; finding T-981 on his own trades: gains peak around 10:40 and are then given back, quick
// re-entries lose): the Kept today line beside Net today, the Desk's after-exit card for 5 minutes after an exit, and
// the per-session gave-back card on Trades › History › Performance. Mocked trades-service bodies (SIMULATED), fixed
// clock. Facts about his own trades only: no buy or sell words, nothing blocked (D-006). Before this round there was no
// lib/keep-gains.js, no Desk card and no Performance card; the Trades drawer read a realised-only peak.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const ADVICE = /\b(buy|sell|should|don['’]t|avoid|stop trading)\b/i;
const EXIT = '2026-10-23T05:11:00+00:00';            // 10:41 IST
const at = (min, sec = 0) => Date.parse(EXIT) + min * 60_000 + sec * 1000;
const AFTER_EXIT = {exit_at: EXIT, name: 'NIFTY 24500 CE', underlying: 'NIFTY', window_minutes: 5,
  show_until: '2026-10-23T05:16:00+00:00', active: true,
  record: {window_minutes: 5, lookback_days: 30, reentries: 7, won: 1, net: -3400, unknown: 0, basis: 'your stored legs'}};

describe('after-exit card (Desk, 5 minutes after a personal exit)', () => {
  it('shows his own re-entry record on the same underlying', () => {
    const card = afterExitCard(AFTER_EXIT, at(2, 30));
    expect(card.title).toBe('You exited NIFTY 24500 CE 2 min ago');
    expect(card.record).toBe('Re-entries within 5 min: 1 of 7 won, net −₹3,400 (last 30 days)');
    const html = text(renderToStaticMarkup(<AfterExitCard afterExit={AFTER_EXIT} now={at(2, 30)} />));
    expect(html).toContain('Re-entries within 5 min: 1 of 7 won, net −₹3,400 (last 30 days)');
    expect(html).not.toMatch(ADVICE);
  });
  it('disappears 5 minutes after the exit (the page clock) and is absent with no exit', () => {
    expect(renderToStaticMarkup(<AfterExitCard afterExit={AFTER_EXIT} now={at(4, 59)} />)).toContain('after-exit-card');
    expect(renderToStaticMarkup(<AfterExitCard afterExit={AFTER_EXIT} now={at(5)} />)).toBe('');
    expect(renderToStaticMarkup(<AfterExitCard afterExit={AFTER_EXIT} now={at(-1)} />)).toBe('');
    expect(renderToStaticMarkup(<AfterExitCard afterExit={null} now={at(1)} />)).toBe('');
  });
  it('says so when there is no re-entry yet or the record is not available', () => {
    expect(afterExitCard({...AFTER_EXIT, record: {...AFTER_EXIT.record, reentries: 0, won: 0, net: null}}, at(0, 10)).record)
      .toBe('No re-entries within 5 min of an exit in the last 30 days.');
    expect(afterExitCard({...AFTER_EXIT, record: null}, at(0, 10)).record).toBe('Your re-entry record is not available.');
    expect(afterExitCard({...AFTER_EXIT, show_until: null, reason: 'window not readable'}, at(0, 10))).toBeNull();
  });
});

