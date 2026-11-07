// @vitest-environment node
// Owner 5 Nov 2026 03:08 ("I don't think tooltip explanation matches with card details"): on Trades every tooltip
// explains THAT element with the numbers the card shows, once, in plain words. Live faults on the open NIFTY NOV 23450 CE
// card: (1) the whole card ended in the generic "stop" glossary entry; (2) the chip "Trailing stop hit · wed 10:17"
// beside "Stop 594.30 · 4.4% away" read as a contradiction, its tooltip "advice from the rule levels (not your stop in
// force), traded 587.30"; (3) "Now" said "last price 02:56" twice, the time positions were READ; (4) the book's expected
// open repeated the GIFT line and "RESEARCH · APPROXIMATE"; (5) a leg's expected open was model jargon. Each case fails on
// the old text. SIMULATED rows shaped like the live 5 Nov 02:56 payload; a fixed clock; behaviour only, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {configContext} from './support/config-context.js';

vi.mock('next/navigation', () => ({usePathname: () => '/personal-trades', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));

import {atOpenBookTitle, atOpenText, buildLanes, openCardView, rowChip, rowView} from '../components/personal/model.js';
import {PersonalTradesView} from '../components/personal/PersonalTrades.jsx';
import {AtOpenLine, tradeCards} from '../components/personal/TradeFile.jsx';
import {wantsGuide} from '../components/CardGuide.jsx';
import {eventMessage} from '../lib/personal-trades.js';
import {titleJoin} from '../lib/ui-core/fact-format.js';
import {FORBIDDEN_SOURCE} from '../lib/ui-core/plain-words.js';

const config = configContext();
const NOW = Date.parse('2026-11-05T03:06:00+05:30');   // Thursday night-time, after the Wed 4 Nov session
const LEAD = 'Your position (personal trade) — rule levels, decision support only, no orders placed. ';
const levels = {status: 'AVAILABLE', stop: 436.1, targets: [576.65, 627.9, 681.15], trailing_stop: 594.3, current_stop: 594.3};
const LEG = {
  id: 'N1', status: 'OPEN', tradingsymbol: 'NIFTY26NOV23450CE', display_name: 'NIFTY NOV 23450 CE', underlying: 'NIFTY',
  kind: 'OPTION', option_type: 'CE', strike: 23450, exchange: 'NFO', side: 'BUY', quantity: 65, lot_size: 65, product: 'NRML',
  avg_price: 519.6, entry_price: 519.6, expiry: '2026-11-23', ltp: 621.75, opened_at: '2026-11-03T08:23:09Z',
  price_at: '2026-11-04T21:26:34Z', price_source: 'KITE_REST_POSITIONS', price_state: 'market closed',
  gross_since_entry: 6639.75, open_pnl: 6639.75, gross_since_entry_basis: 'ESTIMATE_AVERAGE_ENTRY_NO_FILLS: open quantity x (price - average entry (fills not stored)); before charges',
  avg_basis: 'KITE_NET_AVERAGE', risk_now: {stop: 594.3, stop_source: 'MIA_RULE', risk_at_stop: -4525.75, r_multiple_now: 1.22},
  levels, level_sources: {mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 594.3, targets: levels.targets}},
  events: [
    {type: 'TRAIL_MOVED', at: '2026-11-04T03:57:48Z', price: 656, message: `${LEAD}NIFTY26NOV23450CE: the trailing rule moves the stop from 548.3 to 594.3 (peak 656.0).`},
    {type: 'TRAILING_STOP_HIT', at: '2026-11-04T04:47:27Z', price: 587.3, message: `${LEAD}NIFTY26NOV23450CE traded 587.3 — at or through the rule trailing stop 594.3.`},
  ],
  at_open: {rupees: 21980.42, range_rupees: [8217.22, 37170.6], basis: 'delta + gamma (modelled), underlying moved by the implied gap',
    label: 'RESEARCH · APPROXIMATE', gap_pct: 1.653,
    inputs: {spot: 23960.6, spot_source: 'NIFTY last-session close 2026-11-04 (market-data)', spot_kind: 'close', spot_date: '2026-11-04',
      iv: 0.1442, iv_source: 'entry IV of the rule levels'}},
};
const BANK = {...LEG, id: 'B1', tradingsymbol: 'BANKNIFTY26NOV55700CE', display_name: 'BANKNIFTY NOV 55700 CE', underlying: 'BANKNIFTY',
  at_open: {rupees: 19255.63, range_rupees: [6919.57, 33696.33], label: 'RESEARCH · APPROXIMATE', gap_pct: 1.653,
    inputs: {spot: 55913.6, spot_source: 'BANKNIFTY last-session close 2026-11-04 (market-data)', spot_kind: 'close', spot_date: '2026-11-04',
      iv: 0.1375, iv_source: 'entry IV of the rule levels'},
    assumption: "NIFTY's gap applied at an assumed beta of 1 (no beta is measured)"}};
const BOOK = {status: 'OK', label: 'RESEARCH · APPROXIMATE', implied_gap_pct: 1.653, range_pct: [0.653, 2.653],
  line: "GIFT NIFTY implies open ~+1.7% (approximate basis from Kite's previous GIFT close, not the NSE close; range +0.7..+2.7%, not scored yet) · RESEARCH · APPROXIMATE",
  basis_source: 'KITE_PREVIOUS_CLOSE (approximate: not taken at the NSE close)', summary: {sessions: 0, proven_after_sessions: 30, label: 'RESEARCH'},
  advisory: 'advisory only, never an order', rupees: 103422.75, range_rupees: [35992.57, 185748.76], legs_valued: 4, legs_not_valued: 0, legs_assumed_beta: 2};
const ctx = {config, now: NOW, priceQuote: {state: 'MARKET_CLOSED'}, strip: {}, day: {}, learn: false};
const row = {kind: 'open', id: 'N1', p: LEG};
const titleOf = (html, testid) => (new RegExp(`data-testid="${testid}"[^>]*title="([^"]*)"|title="([^"]*)"[^>]*data-testid="${testid}"`).exec(html) || []).slice(1).find(Boolean);
const unescape = s => String(s || '').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&');

describe('owner 5 Nov 03:08: Trades tooltips match the card', () => {
  it('1. the whole card: the contract facts, never the generic stop glossary', () => {
    expect(rowView(row, ctx).title).toBe('NIFTY NOV 23450 CE · BUY · 1 lot (65) · NRML · avg ₹519.60 · expiry Mon 23 Nov');
    const html = renderToStaticMarkup(<PersonalTradesView lanes={buildLanes({positions: {items: [LEG]}, trades: {items: []}, now: NOW})}
      range={{from: '2026-11-04', to: '2026-11-04'}} viewed={new Set()} errors={{}} strip={{}} ctx={ctx} />);
    expect(unescape(titleOf(html, 'trade-row'))).toBe('NIFTY NOV 23450 CE · BUY · 1 lot (65) · NRML · avg ₹519.60 · expiry Mon 23 Nov');
    // the page's elements carry their own tooltips: CardGuide adds no glossary inside it (old: it appended "What it means
    // for you: The planned boundary ..." to every node whose text said "stop")
    expect(html).toMatch(/data-testid="pt-page"[^>]*data-own-tooltip="true"/);
    const inside = {closest: sel => (sel.includes('[data-own-tooltip]') ? {} : null), querySelector: () => null};
    const outside = {closest: () => null, querySelector: () => null};
    expect(wantsGuide(inside)).toBe(false);
    expect(wantsGuide(outside)).toBe(true);
  });

  it('2. the advice chip says what happened and where the stop in force is, in the card\'s numbers; "Wed" keeps its capital', () => {
    const chip = rowChip(row, ctx);
    const c = openCardView(LEG, ctx, chip);
    expect(c.urgent.word).toBe('Rule exit hit · Wed 10:17');          // old: "Trailing stop hit · wed 10:17"
    expect(c.stop.text).toBe('Stop 594.30 · 4.4% away');
    expect(c.urgent.title).toBe("The rule's trailing stop was hit Wed 10:17 at ₹587.30 (the rule said exit). "
      + 'You still hold it; your stop in force is now ₹594.30, 4.4% below the price.');
    expect(c.urgent.title).not.toMatch(/not your stop in force/);
    expect(c.stop.title).toBe('Your stop in force is ₹594.30 (the rule stop), 4.4% below the price.');
  });

  it('3. Now: the price\'s own time once; a read time is never called the last price time', () => {
    const served = {...LEG, price_label: 'Last traded price · Wed 4 Nov close · read 02:56'};
    expect(openCardView(served, ctx).now.title).toBe('Premium now · Last traded price · Wed 4 Nov close · read 02:56');
    // an older server without the label: the client's own words, still "read", never "last price 02:56"
    const bare = openCardView(LEG, ctx).now.title;
    expect(bare).toBe('Premium now · market closed · read 02:56');
    expect(`${bare} ${openCardView(served, ctx).now.title}`).not.toMatch(/last price 02:56/);
  });

  it('4. the book line: one sentence with the line\'s numbers, GIFT said once, no label codes', () => {
    const title = atOpenBookTitle(BOOK);
    expect(title).toBe('If NIFTY opens ~+1.7% (GIFT NIFTY, approximate): your 4 held legs change by about +₹1,03,423, likely between '
      + '+₹35,993 and +₹1,85,749. 2 of them assume the underlying moves like NIFTY. Research estimate, not scored yet; advisory only.');
    const html = renderToStaticMarkup(<AtOpenLine a={BOOK} testId="at-open-total" total />);
    const shown = unescape(titleOf(html, 'at-open-total'));
    expect(shown).toBe(title);
    expect(shown.match(/GIFT/g)).toHaveLength(1);
    expect(shown).not.toMatch(/RESEARCH|APPROXIMATE/);                // old: "RESEARCH · APPROXIMATE" three times
  });

  it('5. a leg\'s expected open in plain words with the card\'s figure; a BANKNIFTY leg says it assumes NIFTY\'s move', () => {
    const v = atOpenText(LEG.at_open, LEG);
    expect(v.text).toBe('At open ≈ +₹21,980');
    expect(v.title).toBe('If NIFTY opens ~+1.7% from its 4 Nov close (23,960.60), this option likely changes by about +₹21,980 '
      + '(between +₹8,217 and +₹37,171). Option model with IV 14.4% (from entry). Research estimate (approximate basis); advisory only.');
    expect(v.title).not.toMatch(/delta|gamma|market-data|RESEARCH|2026-11-04/);
    const b = atOpenText(BANK.at_open, BANK).title;
    expect(b).toMatch(/^If NIFTY opens ~\+1\.7% and BANKNIFTY moves the same from its 4 Nov close \(55,913\.60\), this option likely changes by about \+₹19,256/);
    expect(b).toContain('Assumes BANKNIFTY moves like NIFTY (no beta is measured).');
    // T-2813: a measured gap ratio replaces the assumption in the words
    const mm = atOpenText({...BANK.at_open, beta: 1.13, assumption: undefined}, {...BANK, underlying: 'M&M'}).title;
    expect(mm).toMatch(/and M&M moves about 1\.13× as much from/);
    expect(mm).toContain("Ratio measured from M&M's opens over 2 years (RESEARCH).");
    expect(mm).not.toContain('no beta is measured');
  });

  it('6. the detail cards: no internal codes in any tooltip, events without the repeated lead sentence', () => {
    const html = renderToStaticMarkup(<>{tradeCards(row, ctx).map(c => <article key={c.id}>{c.body}{c.full || null}{c.detail || null}</article>)}</>);
    const titles = [...html.matchAll(/title="([^"]*)"/g)].map(m => unescape(m[1]));
    const codes = new RegExp(FORBIDDEN_SOURCE);
    expect(titles.filter(t => codes.test(t))).toEqual([]);           // old: "Basis KITE_NET_AVERAGE", "ESTIMATE_AVERAGE_ENTRY_NO_FILLS: ..."
    expect(titles.filter(t => /^Your position \(personal trade\)/.test(t))).toEqual([]);
    expect(eventMessage(LEG.events[1])).toBe('NIFTY26NOV23450CE traded 587.3 — at or through the rule trailing stop 594.3.');
  });

  it('the one title join says each part once', () => {
    expect(titleJoin('Premium now', 'live', 'live · Kite stream')).toBe('Premium now · live · Kite stream');
    expect(titleJoin('a', null, '', 'a', ['b'])).toBe('a · b');
  });
});
