// T-2764 (owner 4 Nov 2026): GIFT NIFTY in the market strip (price, change since the NSE close, the implied-open line
// labelled RESEARCH), the Dashboard's Morning brief line, the Trades expected-open words, and no strip item cut with an
// ellipsis (the strip wraps instead). Every figure is the server's (market-data's one estimate, the Tracker's at_open);
// these check the views and the words. Fixed data, no network, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/home', useRouter: () => ({push: () => {}})}));

import MarketPanel from '../components/shell/MarketPanel.jsx';
import {giftView, indicesView, openWords} from '../components/shell/market-panel.js';
import {phaseCardView} from '../components/dashboard/PhaseCard.jsx';
import {atOpenText} from '../lib/at-open-words';

const OK = {status: 'OK', label: 'RESEARCH', gift_change_pct: 0.4, implied_gap_pct: 0.4,
  line: 'GIFT NIFTY implies open ~+0.4% (range +0.1..+0.7%, error ±0.3% from 6 sessions) · RESEARCH',
  short_line: 'implies open ~+0.4% (range +0.1..+0.7%, error ±0.3% from 6 sessions)', advisory: 'advisory only, never an order',
  last_quote: {at: '2026-11-05T08:30:00+05:30', ltp: 25200, tradingsymbol: 'GIFTNIFTY26NOVFUT'}};

describe('the strip GIFT NIFTY row and implied open', () => {
  it('an OK estimate gives the GIFT row (price, change since the close) and the labelled line', () => {
    const v = giftView(OK);
    expect(v.row).toMatchObject({name: 'GIFT NIFTY', short: 'GIFT Nifty', last: '25,200.00', change: '▲ +0.40%', ageState: 'gift'});
    expect(v.row.title).toContain('change since the last NSE close');
    // UI refinement X15: one plain sentence labelled an estimate; the full line is the tooltip
    expect(v.implied).toMatchObject({text: 'GIFT Nifty points to a +0.4 % open', label: 'estimate'});
  });

  it('no estimate: the last GIFT price with no change and no line; the reason is the row title', () => {
    const v = giftView({status: 'NO_BASIS', reason: 'no GIFT price at the 2026-11-04 NSE close', label: 'RESEARCH',
      last_quote: OK.last_quote});
    expect(v.row.change).toBe('—');
    expect(v.row.title).toContain('no GIFT price at the 2026-11-04 NSE close');
    expect(v.implied).toBeNull();
    expect(giftView(undefined)).toEqual({row: null, implied: null});
  });

  it('owner 5 Nov: the live value leads the row (price, change since the NSE close, its live time)', () => {
    const live = {ltp: 24344, change: 394, change_pct: 1.64, reference: 'NSE_CLOSE', tradingsymbol: 'GIFT NIFTY',
      quote_time: '2026-11-05T00:30:00+05:30', state: 'LIVE'};
    const v = giftView({...OK, live});
    expect(v.row).toMatchObject({last: '24,344.00', change: '▲ +1.64%'});
    expect(v.row.title).toContain('live 00:30 IST');
    expect(v.row.title).toContain('change since the last NSE close');
    // a stale value (no fresh trade inside GIFT's hours): its last trade time
    const k = giftView({status: 'NO_BASIS', reason: 'x', live: {...live, state: 'STALE'}});
    expect(k.row.title).toContain('last trade 00:30 IST');
    expect(giftView({...OK, live: null}).row.last).toBe('25,200.00');   // no live value: the last recorded read
  });

  it('the row joins the index list after India VIX, outside the shared price age', () => {
    const view = indicesView({indices: {indices: [], vix: {current: 12.5, percent_change: 1}, gift_nifty: OK}}, Date.parse('2026-11-05T03:00:00Z'), null);
    expect(view.rows.at(-1).name).toBe('GIFT NIFTY');
    expect(view.rows.at(-2).name).toBe('India VIX');
    expect(view.age.title || '').not.toContain('GIFT');
    expect(view.implied.label).toBe('estimate');
  });

  it('the strip draws the implied line with its estimate label', () => {
    const html = renderToStaticMarkup(<MarketPanel status={{indices: {indices: [], vix: {current: 12.5}, gift_nifty: OK}}} now={Date.parse('2026-11-05T03:00:00Z')} risk={null} />);
    expect(html).toMatch(/data-testid="gift-implied"[^>]*>.*GIFT Nifty points to a \+0\.4 % open.*\(estimate\)/);
    expect(html).not.toMatch(/data-testid="gift-implied"[^>]*>[^<]*range/);
    expect(html).toMatch(/data-index="GIFT NIFTY"/);
  });
});

describe('no strip item is cut with an ellipsis (it wraps instead)', () => {
  const css = readFileSync(new URL('../components/shell/Shell.module.css', import.meta.url), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  // owner 4 Nov: the status chips live in the header (StatusChips.jsx, .chips wraps there); the strip holds the prices
  const STRIP = ['.mkt', '.mktWarn', '.ticker', '.tickerTrack', '.mktTable', '.mktTable tbody', '.chips', '.chip'];
  const rulesOf = (sel) => [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)]
    .filter(([, s]) => s.split(',').map(x => x.trim()).some(x => x === sel)).map(([, , body]) => body);

  it.each(STRIP)('%s never ends its words in an ellipsis', (sel) => {
    for (const body of rulesOf(sel)) expect(body).not.toMatch(/text-overflow:\s*ellipsis/);
  });

  it('the strip and its parts wrap to another line instead of running off or truncating', () => {
    expect(rulesOf('.mkt').join(';')).toMatch(/flex-wrap: wrap/);
    expect(rulesOf('.mkt').join(';')).toMatch(/min-height:/);
    expect(rulesOf('.chips').join(';')).toMatch(/flex-wrap: wrap/);
    expect(rulesOf('.mktTable tbody').join(';')).toMatch(/flex-wrap: wrap/);
    expect(rulesOf('.tickerTrack').join(';')).toMatch(/max-width: 100%/);
  });
});

describe('Dashboard Morning brief line', () => {
  it('the estimate line leads the card while an open is ahead; no line otherwise', () => {
    const plan = {previous_session: null};
    const brief = phaseCardView({id: 'PREOPEN'}, plan, OK);
    // T-3799 (owner 17 Nov 2026: "(range ..., error ±0.4% from 24 sessions)" and "· RESEARCH"): plain sentences from the
    // estimate's own fields; the served line only when they are missing
    const said = 'GIFT NIFTY points to an opening near +0.4% against the NSE NIFTY close. It is an estimate, not yet proven.';
    expect(brief.lines[0]).toBe(said);
    expect(phaseCardView({id: 'CLOSED', date: '2026-11-04'}, plan, OK).lines[0]).toBe(said);
    const full = phaseCardView({id: 'PREOPEN'}, plan, {...OK, implied_gap_pct: 0.026, range_pct: [-0.348, 0.4], summary: {mean_abs_error_pct: 0.374, sessions: 24}}).lines[0];
    expect(full).toBe('GIFT NIFTY points to an opening near 0.0% against the NSE NIFTY close (likely between −0.3% and +0.4%). It is an estimate, off by about 0.4% on average over the last 24 sessions, not yet proven.');
    expect(full).not.toMatch(/RESEARCH|±|\.\./);
    // enough sessions behind it (the service's own proven_after_sessions): no longer said to be unproven
    const proven = phaseCardView({id: 'PREOPEN'}, plan, {...OK, summary: {mean_abs_error_pct: 0.342, sessions: 40, proven_after_sessions: 30}}).lines[0];
    expect(proven).toMatch(/off by about 0\.3% on average over the last 40 sessions\.$/);
    expect(phaseCardView({id: 'PREOPEN'}, plan, {status: 'OK', line: 'served words'}).lines[0]).toBe('served words');
    expect(phaseCardView({id: 'PREOPEN'}, plan, {status: 'NO_QUOTE', line: 'x'}).lines).not.toContain('x');
  });
});

describe('Trades expected-open words', () => {
  it('owner 5 Nov: the Tracker figure and band in few words; the basis and the reason are the tooltip', () => {
    expect(atOpenText({rupees: 4200, range_rupees: [2100, 6300], label: 'RESEARCH', basis: 'delta + gamma'}))
      .toMatchObject({valued: true, text: 'At open ≈ +₹4,200', label: 'RESEARCH', tone: 'up'});
    expect(atOpenText({rupees: -350.4, range_rupees: null, label: 'RESEARCH · APPROXIMATE'}).text).toBe('At open ≈ −₹350');
    // owner 5 Nov 03:00: three figures on a card read as a sum: ONE figure on the card, the band in the tooltip
    expect(atOpenText({rupees: 4200, range_rupees: [2100, 6300], label: 'RESEARCH · APPROXIMATE'}).title)
      .toContain('likely changes by about +₹4,200 (between +₹2,100 and +₹6,300)');
    const no = atOpenText({unavailable: 'no implied volatility for this leg', label: 'RESEARCH'});
    expect(no).toMatchObject({valued: false, text: 'At open —'});          // old: "At the expected open: not estimated (...)"
    expect(no.title).toContain('no implied volatility for this leg');
    expect(atOpenText(null)).toBeNull();
    expect(atOpenText({rupees: null, label: 'RESEARCH'})).toBeNull();
  });
  it('the strip and the Trades total say the implied open in few words (one reader); the full line is the tooltip', () => {
    const up = {...OK, implied_gap_pct: 1.7};
    expect(openWords(up)).toBe('open ~+1.7%');
    expect(openWords(OK)).toBe('open ~+0.4%');
    expect(openWords({status: 'NO_BASIS'})).toBeNull();
    expect(giftView(up).implied).toMatchObject({text: 'GIFT Nifty points to a +1.7 % open', title: expect.stringContaining(up.line)});   // X15
  });
  it('market-data 5 Nov: outside GIFT hours the row says when GIFT opens; with no read at the NSE close it says why there is no change', () => {
    const live = {ltp: 24600, tradingsymbol: 'GIFT NIFTY', quote_time: '2026-11-05T21:14:00+05:30', state: 'CLOSED',
      closed_text: 'GIFT closed until 06:30', change_pct: null, reference: null,
      reference_reason: 'no GIFT NIFTY read at the last NSE close: change not known'};
    const {row} = giftView({...OK, live});
    expect(row.title).toContain('GIFT closed until 06:30 · last trade 21:14 IST');   // old: 'last trade 21:14 IST' only
    expect(row.title).toContain('no GIFT NIFTY read at the last NSE close');
    expect(row.change).toBe('—');
    expect(row.title).not.toMatch(/previous close \(Kite\)/);
  });
});
