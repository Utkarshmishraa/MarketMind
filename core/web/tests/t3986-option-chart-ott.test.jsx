// T-3986 (live 17 Nov 2026, Option chain › Option chart): the card said 'The data service sends no option OTT line value'
// and 'OTT line: not available' beside 'Option above its OTT' and ▲/▼ OTT on every strike; BANKEX showed a literal
// 'OTT n/a' on every strike and 'Waiting for 5-minute candles' two hours into the session. Root causes (web part): the
// service sends the OTT reading (above or under, and the distance while above) but never the line, and the card
// said only the second half; with no reading at all it still drew a verdict chip ('OTT reading n/a') and 'OTT n/a';
// an answered read with no candles was shown as still waiting. Fails on the old code: 'OTT n/a' / a verdict with no
// reading; "Waiting for" after the read answered. SIMULATED fixtures, no clock. (BSE option candles and the index
// chart of BSE indices are the market-data service's.)
import {describe, expect, it} from 'vitest';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import {OptionChartView, candlesEmpty, ottReading} from '../components/market-insight/OptionChartTab.jsx';
import * as F from './market-insight-fixtures';

const noop = () => {};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const base = {session: F.OPEN, now: F.NOW};
const view = (over = {}) => renderToStaticMarkup(<OptionChartView symbol="NIFTY" setSymbol={noop} optionType="CE" setOptionType={noop} strike={25000}
  setStrike={noop} active={F.q(F.ACTIVE)} candles={F.q(F.CANDLES)} atm={F.q(F.ATM)} {...base} {...over} />);

describe('T-3986 the OTT reading of one option', () => {
  it('a reading: above or under, the distance only while above', () => {
    expect(ottReading({opt_above_ott: true, opt_distance: 0.35})).toMatchObject({above: true, arrow: '▲ OTT', short: 'Above its OTT', distance: '+0.35 pts'});
    expect(ottReading({opt_above_ott: false, opt_distance: null})).toMatchObject({above: false, arrow: '▼ OTT', short: 'Under its OTT', distance: null});
    expect(ottReading({opt_above_ott: false, opt_distance: 2}).distance).toBeNull();   // a distance is sent only above
  });
  it('no reading: nothing to say', () => {
    for (const none of [null, undefined, {}, {opt_above_ott: null, opt_distance: 1.2}]) expect(ottReading(none)).toBeNull();
  });
});

describe('T-3986 the option chart card', () => {
  it('with a reading: the verdict, the arrows, and that the line itself is not sent, said once and not against the verdict', () => {
    const html = view();
    const t = text(html);
    expect(html).toContain('data-testid="option-ott-verdict"');
    expect(t).toContain('Option above its OTT (rule reading, unvalidated)');
    expect(t).toContain('▲ OTT');
    expect(t).toContain('+3.25 pts');
    expect(t).toContain('it sends no line value, so no line is drawn');
    expect(t).not.toContain('The data service sends no option OTT line value');
    expect(t).not.toContain('OTT line: not available');
  });

  it('with no reading (an index or strike outside the readings sent): no verdict, no arrow, no "n/a"', () => {
    const all = view({atm: F.q({...F.ATM, data: []})});
    const html = all.slice(0, all.indexOf('Option premium ADX'));   // the option chart card and its strike chips
    const t = text(html);
    expect(html).not.toContain('data-testid="option-ott-verdict"');
    expect(html).not.toMatch(/data-ott=/);
    expect(t).not.toMatch(/OTT n\/a|OTT reading n\/a|above its OTT|under its OTT|▲ OTT|▼ OTT/i);
    expect(t).toContain('No OTT reading is sent for this option');
  });

  it('an option under its OTT says under, with no distance', () => {
    const t = text(view({optionType: 'PE', active: F.q({...F.ACTIVE, active_contracts: F.ACTIVE.active_contracts.map(c => ({...c, option_type: 'PE'}))})}));
    expect(t).toContain('Option under its OTT (rule reading, unvalidated)');
    expect(t).toContain('Sent only while the option is above its OTT');
    expect(t).not.toContain('+3.25 pts');
  });
});

describe('T-3986 the candle pane says what it knows', () => {
  const label = 'BANKEX 70300 CE';
  it('waits only while the read is out', () => {
    expect(candlesEmpty({data: null, error: '', loading: true}, label)).toEqual({state: 'waiting', what: `5-minute candles for ${label}`});
  });
  it('an answered read with no candles is not "waiting"', () => {
    const e = candlesEmpty({data: {success: true, data: {candles: []}}, error: '', loading: false}, label);
    expect(e.state).toBe('none');
    expect(e.title).toBe('No 5-minute candles for BANKEX 70300 CE today');
    expect(e.reason).toMatch(/no trade is recorded for this contract today/);
    const t = text(view({candles: F.q({success: true, data: {...F.CANDLES.data, candles: []}})}));
    expect(t).toContain('No 5-minute candles for NIFTY 50 25000 CE today');
    expect(t).not.toContain('Waiting for');
  });
  it('candles of an earlier session say which session, never "today" (owner 19 Nov 2026: a stale chain)', () => {
    const older = {success: true, data: {...F.CANDLES.data, candles: [], session: '2026-11-20', session_words: 'the session of Fri 20 Nov 2026', stale_chain: true}};
    expect(candlesEmpty({data: older, error: '', loading: false}, label).title).toBe('No 5-minute candles for BANKEX 70300 CE in the session of Fri 20 Nov 2026');
    const t = text(view({candles: F.q({...older, data: {...older.data, candles: F.CANDLES.data.candles}})}));
    expect(t).toContain('the session of Fri 20 Nov 2026');
    expect(t).toContain('not today');
    const today = {success: true, data: {...F.CANDLES.data, session: '2026-11-20', session_words: "today's session"}};
    expect(text(view({candles: F.q(today)}))).not.toContain('not today');
  });
  it('a failed read says why', () => {
    expect(candlesEmpty({data: null, error: 'timed out', loading: false}, label)).toMatchObject({state: 'unavailable', reason: 'timed out'});
  });
});
