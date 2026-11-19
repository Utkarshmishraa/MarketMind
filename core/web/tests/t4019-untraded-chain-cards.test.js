// @vitest-environment node
// T-4019 (hand-back of T-3979..T-3989, 17 Nov 2026), web part on the Option chain page: the tiles of a chain not traded
// near the price already say "Not traded" (T-3981), but 'What to check now' and 'What this means' still stated its
// crowded strikes, puts vs calls and straddle as facts. Root cause: only the tiles asked untradedNearPrice. Fails on
// the old code: 'Watch 71,700 (most puts ...)', 'puts vs calls 1.12', 'Room: ...' on the BANKEX-like read. SIMULATED
// fixtures. (Left for the services: the decision and direction reads' coverage rule and the near-price signals of the
// BSE indices; the Charts page parts belong to that page.)
import {describe, expect, it} from 'vitest';
import {checkNow} from '../components/market-insight/check-now.js';
import {NOT_TRADED, crowdingWords, roomLead} from '../components/market-insight/options-model.js';
import * as F from './market-insight-fixtures.js';

const row = (strike, ce, pe) => ({strike, ce_oi: ce, pe_oi: pe, ce_ltp: 400, pe_ltp: 1200});
const BANKEX = {...F.OI, symbol: 'BANKEX', atm_strike: 70300, spot_price: 70259,
  strike_comparison: [row(70000, 5460, 1320), row(70100, 0, 0), row(70200, 60, 0), row(70300, 0, 0), row(70400, 0, 0), row(70500, 1620, 0), row(71700, 0, 18000)]};
const EXPIRY = {known: true, isExpiryDay: false, sessionsLeft: 5, todayOpen: true, label: 'Tue 13 Oct'};
const lineOf = (out, id) => out.lines.find(l => l.id === id)?.text;

describe('T-4019 a chain not traded near the price states no walls on its cards', () => {
  const out = checkNow({name: 'BANKEX', oi: BANKEX, spot: 70259, expiry: EXPIRY, iv: '14.0%'});
  it('What to check now: no crowded strike, no puts vs calls, no straddle premium', () => {
    expect(lineOf(out, 'levels')).toBe(`${NOT_TRADED}. No crowded strike is stated: it would come from far strikes or old quotes.`);
    expect(lineOf(out, 'levels')).not.toMatch(/Watch|most calls|most puts|Max pain/);
    expect(lineOf(out, 'buying')).toMatch(/^Expires in 4 sessions · Tue 13 Oct\. No straddle premium is stated/);
    expect(lineOf(out, 'buying')).not.toMatch(/\d pts/);
    expect(out.lines.map(l => l.text).join(' ')).not.toMatch(/puts vs calls \d/);
  });
  it('What this means: the face and the drawer say not traded, never a room or a gap between strikes', () => {
    expect(roomLead(BANKEX, {spot: 70259})).toEqual({text: `${NOT_TRADED}. No room to a crowded strike is stated.`, untraded: true});
    const words = crowdingWords(BANKEX);
    expect(words.lead).toBe(`${NOT_TRADED}.`);
    expect(`${words.lead} ${words.more} ${words.caveat}`).not.toMatch(/\d{2},?\d{3}|pts apart|Puts vs calls over/);
  });
  it('a traded chain keeps its levels, its ratio and its room', () => {
    const traded = checkNow({name: 'NIFTY', oi: F.OI, spot: 25010.5, expiry: EXPIRY, iv: '10.0%'});
    expect(lineOf(traded, 'levels')).toMatch(/^Watch 25,200 \(most calls/);
    expect(lineOf(traded, 'buying')).toContain('Straddle premium at the nearest strike');
    expect(roomLead(F.OI, {spot: 25010.5}).text).toMatch(/^Room: /);
    expect(crowdingWords(F.OI).lead).toMatch(/pts apart/);
  });
});
