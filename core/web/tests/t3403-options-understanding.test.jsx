// T-3403 (owner 12 Nov 2026: "the user does not understand the options page at all: what to check and what it means"):
// the Options page is rebuilt for understanding without losing information.
//  - a first card "What to check now" says, in four plain lines with their numbers, which way the index leans, how strong,
//    which levels matter and what options cost now, built only from the facts the page already serves;
//  - every card says what it means for you on one line under its title, its longer explanation behind its detail;
//  - every option term (puts vs calls, positions, max pain, volatility, straddle premium, written ...) is explained in one
//    short plain line on the first card that says it, in the page's reading order.
// Fails on the old code: check-now.js and page-words.js did not exist, the page had no "check" card, no card had a
// meaning line, and no face explained its terms. SIMULATED fixture payloads, fixed clock (F.NOW).
import {describe, expect, it, vi} from 'vitest';
import {checkNow} from '../components/market-insight/check-now.js';
import {directionMeter} from '../components/market-insight/direction-meter.js';
import {nearPriceLead} from '../components/market-insight/options-model.js';
import {CARD_MEANINGS, FACE_TERMS, firstUses, termsIn} from '../components/market-insight/page-words.js';
import {Readings, VerdictBand, gridCards, revealCard, optionsScreen, withTermNotes} from '../components/market-insight/InsightScreen.jsx';
import {glossaryEntry} from '../lib/glossary';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {renderWithQuery} from './support/render-query';
import {BANNED_CASED} from './support/plain-words-guard';
import * as F from './market-insight-fixtures.js';

vi.setSystemTime(F.NOW);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim();
const vote = (id, v) => ({id, weight_pct: 20, status: 'OK', vote: v});
const decision = (direction, score, votes) => ({data: {...F.DECISION, direction, confluence_score: score, components: votes}, error: '', loading: false});
const blank = () => ({LONG_BUILDUP: [], SHORT_BUILDUP: [], SHORT_COVERING: [], LONG_UNWINDING: [], UNCLASSIFIED: []});
const near = (ce = {}, pe = {}) => nearPriceLead({strikes: 5, lines: [], counts: {ce: {...blank(), ...ce}, pe: {...blank(), ...pe}}});
const EXPIRY = {known: true, isExpiryDay: false, sessionsLeft: 5, todayOpen: true, label: 'Tue 13 Oct'};
// T-4052: which strikes to watch, how far, as of when, and what a close beyond each means for the options open there
const LEVELS = 'Watch 25,200 (most calls, 190 pts above) and 24,900 (most puts, 110 pts below), as of 10:04 IST; at expiry a close above 25,200 puts the calls open there in the money; a close below 24,900 puts the puts open there in the money. Max pain 24,950. Crowded strikes, not tested as price barriers.';
const BUYING = 'Expires in 4 sessions · Tue 13 Oct. Straddle premium at the nearest strike · 215.4 pts (volatility 10.0%): approximate breakeven distance at expiry before costs; a call and a put bought at 25,000 together gain at expiry only beyond that.';
const lineOf = (out, id) => out.lines.find(l => l.id === id)?.text;

describe('T-3403 What to check now: four plain lines from the served facts', () => {
  const base = {name: 'NIFTY', oi: F.OI, spot: 25010.5, expiry: EXPIRY, iv: '10.0%'};

  it('lean up: the score, its input votes, the near-price lean agreeing, puts vs calls, the levels and the cost of buying', () => {
    const meter = directionMeter('NIFTY', decision('BULLISH', 66, [vote('pcr_oi', 1), vote('writer_pressure', 1), vote('option_trend', 0)]));
    const out = checkNow({...base, meter, near: near({LONG_BUILDUP: [25050, 25100]})});
    expect(out.lean).toBe('up');
    expect(out.lines.map(l => l.label)).toEqual(['Lean', 'Strength', 'Levels', 'Buying options']);
    expect(lineOf(out, 'lean')).toBe('NIFTY leans up: direction score 66 of 100 (50 = neutral), untested; up needs 60 or more, down 40 or less; its inputs, the near-price signals among them, vote 2 up · 1 neutral.');
    expect(lineOf(out, 'strength')).toBe('New positions near the price agree; puts vs calls 1.12 over all recorded strikes (more puts open).');
    expect(lineOf(out, 'levels')).toBe(LEVELS);
    expect(lineOf(out, 'buying')).toBe(BUYING);
    expect(out.note).toMatch(/untested\. Not advice\.$/);
  });

  it('lean down: the score says down and the near-price positions disagree, said so', () => {
    const meter = directionMeter('NIFTY', decision('BEARISH', 31, [vote('pcr_oi', -1), vote('writer_pressure', -1), vote('underlying_alphatrend', 1)]));
    const out = checkNow({...base, meter, near: near({LONG_BUILDUP: [25050]})});
    expect(out.lean).toBe('down');
    expect(lineOf(out, 'lean')).toBe('NIFTY leans down: direction score 31 of 100 (50 = neutral), untested; up needs 60 or more, down 40 or less; its inputs, the near-price signals among them, vote 1 up · 2 down.');
    expect(lineOf(out, 'strength')).toBe('Weak: new positions near the price do not agree; puts vs calls 1.12 over all recorded strikes (more puts open).');
  });

  it('neutral: no clear lean, mixed near-price positions; closed market and expiry day say so', () => {
    const meter = directionMeter('NIFTY', decision('NEUTRAL', 50, [vote('pcr_oi', 1), vote('writer_pressure', -1)]));
    const mixed = near({LONG_BUILDUP: [25050]}, {LONG_BUILDUP: [25000]});
    expect(mixed.lean).toBe('mixed');
    const out = checkNow({...base, meter, near: mixed, closed: true, expiry: {...EXPIRY, isExpiryDay: true}});
    expect(out.lean).toBe('neutral');
    expect(lineOf(out, 'lean')).toBe('NIFTY has no clear lean: direction score 50 of 100 (50 = neutral), untested; up needs 60 or more, down 40 or less; its inputs, the near-price signals among them, vote 1 up · 1 down.');
    expect(lineOf(out, 'strength')).toMatch(/^New positions near the price agree; /);
    expect(lineOf(out, 'buying')).toMatch(/^Expiry today: option prices and volatility are unstable with under 1 day left\. Straddle premium at the nearest strike · 215\.4 pts/);
    expect(out.note).toMatch(/^Market closed: the last session's readings\./);
  });

  it('without the score it leans by the near-price positions; without a live price no distances; missing reads are said', () => {
    const out = checkNow({...base, near: near({}, {LONG_BUILDUP: [25000]}), spot: null});
    expect(out.lean).toBe('down');
    expect(lineOf(out, 'lean')).toBe('NIFTY leans down near the price; the direction score is not read yet.');
    expect(lineOf(out, 'levels')).toBe('Watch 25,200 (most calls) and 24,900 (most puts), as of 10:04 IST; at expiry a close above 25,200 puts the calls open there in the money; a close below 24,900 puts the puts open there in the money. Max pain 24,950. Crowded strikes, not tested as price barriers.');
    const none = checkNow({name: 'NIFTY'});
    expect(none.lean).toBeNull();
    expect(lineOf(none, 'levels')).toBe('The option positions are not read yet.');
    expect(lineOf(none, 'buying')).toBe('Expiry not read yet; the straddle premium at the nearest strike is not in this read yet.');
  });

  it('never says buy, sell, avoid, support or resistance', () => {
    const meter = directionMeter('NIFTY', decision('BULLISH', 80, [vote('pcr_oi', 1)]));
    const all = checkNow({...base, meter, near: near({LONG_BUILDUP: [25050]})}).lines.map(l => l.text).join(' ');
    expect(all).not.toMatch(/\b(buy now|sell now|avoid|support|resistance|recommend)\b/i);
  });
});

// the page as drawn from the fixtures, in its reading order, with the research cards (past ideas, Ask) joining the grid
function page(data = SCREEN_DATA) {
  const {cards} = optionsScreen({symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
    ui: {bandWhy: '', aWhy: false, term: '', learn: false}, now: F.NOW, actions: new Proxy({}, {get: () => () => {}}),
    renderers: FIXTURE_RENDERERS, data, staleAfter: F.CONTEXT_CONFIG.stale_after_seconds, placed: true});
  const extra = [{id: 'ideas', title: 'Past ideas on NIFTY 50', urgency: 'info', body: <p>None open now</p>},
    {id: 'ask', title: 'Ask about this', urgency: 'info', body: <p>Ask about NIFTY</p>}];
  return withTermNotes(gridCards(cards, extra, 'session'));
}
const face = card => text(renderWithQuery(<>{card.body}{card.footer || null}</>));

describe('T-3403 the page: summary first, a meaning line on every card, no term unexplained', () => {
  const direction = Object.fromEntries(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(x => [x, decision('BULLISH', 66, [vote('pcr_oi', 1)])]));

  it('What to check now is the first card, drawn from the page reads, with its long reading in the drawer', () => {
    const cards = page({...SCREEN_DATA, direction});
    expect(cards[0].id).toBe('check');
    expect(cards[0].urgency).toBe('act');
    expect(cards[0].calm).toBe(true);   // first, but no "Act now" word: nothing to act on of its own
    const f = face(cards[0]);
    expect(f).toContain('NIFTY 50 leans up: direction score 66 of 100');   // T-3813: the one display name
    expect(f).toContain('Watch 25,200 (most calls, 190 pts above) and 24,900 (most puts, 110 pts below), as of 10:04 IST');
    expect(f).toMatch(/Straddle premium at the nearest strike · 215\.4 pts/);
    expect(text(renderWithQuery(<>{cards[0].detail}</>))).toMatch(/not yet tested on past data/);
  });

  it('the verdict is its own full-width band: the lean and levels in view, the working collapsed', () => {
    const [check] = page({...SCREEN_DATA, direction});
    const out = renderWithQuery(<VerdictBand card={check} />);
    expect(out).toContain('data-testid="option-verdict"');
    const open = out.slice(0, out.indexOf('<details class'));
    expect(text(open)).toContain('NIFTY 50 leans up: direction score 66 of 100');
    expect(text(out.slice(out.indexOf('How this is worked out')))).toMatch(/not yet tested on past data/);
  });

  it('every card says what it means for you first, and has its longer help', () => {
    const cards = page({...SCREEN_DATA, direction});
    for (const id of ['check', 'ladder', 'change', 'signals', 'direction', 'means', 'iv', 'find']) expect(cards.map(c => c.id)).toContain(id);
    for (const c of cards) {
      const meaning = CARD_MEANINGS[c.id]?.meaning;
      expect(meaning, c.id).toBeTruthy();
      expect(face(c).startsWith(meaning) || c.id === 'ideas' || c.id === 'ask', c.id).toBe(true);
      if (!['ideas', 'ask'].includes(c.id)) expect(c.help, c.id).toBe(CARD_MEANINGS[c.id].help);
      expect(BANNED_CASED(meaning), c.id).toBe(false);
      expect(meaning.length, c.id).toBeLessThan(100);   // one line (T-3268: short on-screen text)
    }
  });

  it('no option term on a face before its one-line explanation (this card or an earlier one)', () => {
    for (const data of [SCREEN_DATA, {...SCREEN_DATA, direction}]) {
      const explained = new Set();
      let said = 0;
      for (const c of page(data)) {
        const html = renderWithQuery(<>{c.body}{c.footer || null}</>);
        for (const m of html.matchAll(/data-term-note="([\w-]+)"/g)) explained.add(m[1]);
        const used = termsIn(face(c));
        said += used.length;
        expect(used.filter(id => !explained.has(id)), c.id).toEqual([]);
      }
      expect(said).toBeGreaterThan(5);
      for (const id of ['pcr', 'maxpain', 'straddle', 'iv', 'oi']) expect(explained.has(id), id).toBe(true);
    }
  });

  it('a term is explained once, on the first card that says it', () => {
    expect(firstUses([{id: 'a', faceText: 'Puts vs calls 1.12, max pain 24,950'}, {id: 'b', faceText: 'max pain and volatility'}]))
      .toEqual({a: ['pcr', 'maxpain'], b: ['iv']});
    expect(termsIn('Calls being written at 25,050; one lot of 75')).toEqual(['written', 'lot']);
  });

  it('every face term has a short plain line in the one glossary', () => {
    for (const {id} of FACE_TERMS) {
      const short = glossaryEntry(id)?.short;
      expect(short, id).toBeTruthy();
      expect(BANNED_CASED(short) || /\b(PCR|OI|ATM)\b/.test(short), id).toBe(false);
      expect(short.length, id).toBeLessThan(100);   // T-3268: short on-screen text
    }
  });
});

describe('Owner 9 Dec 2026: one verdict, the chain high, the other readings one press away', () => {
  it('the near-price lines never state a second direction', () => {
    const near = {counts: {ce: {LONG_UNWINDING: [25100]}, pe: {LONG_BUILDUP: [25000]}}};
    const lead = nearPriceLead(near);
    expect(lead.lean).toBe('down');
    expect(lead.text).not.toMatch(/leans?\b/i);
    const check = checkNow({name: 'NIFTY 50', meter: {score: 66, lean: 'up', agreement: '3 up'}, near: lead});
    const strength = check.lines.find(l => l.id === 'strength').text;
    expect(strength).toBe('Weak: new positions near the price do not agree.');
    expect(check.lines.map(l => l.text).join(' ').match(/leans (up|down)/gi)).toHaveLength(1);
  });

  it('the secondary cards are folded under one line that names a card needing attention', () => {
    const cards = [{id: 'iv', title: 'Volatility by strike', urgency: 'act', body: <p>x</p>}];
    const out = renderWithQuery(<Readings cards={cards} />);
    expect(out).toContain('data-testid="option-readings"');
    expect(out).not.toMatch(/<details[^>]*\sopen/);
    expect(text(out)).toContain('check: Volatility by strike');
    expect(renderWithQuery(<Readings cards={cards} fold={false} />)).not.toContain('data-testid="option-readings"');
  });

  it('a button that points at a folded card opens the fold first', () => {
    const fold = {open: false};
    const el = {closest: () => fold, scrollIntoView: () => {}};
    const raf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = f => f();
    expect(revealCard('option-chart', {querySelector: () => el})).toBe(true);
    globalThis.requestAnimationFrame = raf;
    expect(fold.open).toBe(true);
    expect(revealCard('nothing', {querySelector: () => null})).toBe(false);
  });
});
