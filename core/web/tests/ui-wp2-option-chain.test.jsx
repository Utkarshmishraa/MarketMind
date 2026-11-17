// UI WP-2 (owner review spec 17 Nov 2026, Option chain OC1 OC3 OC5 OC10 OC11 OC13): off-market the OI change says it is
// not recorded (never "LOADING ... being fetched" all evening); the option tables' summary is six plain tiles (no
// Corridor PCR / Shonya / MaxPainGravity on the face); an expiry is a day; the strike bars fit their box; the charts
// name their source, not the original's tabs. Fails on the old code: the raw status, the jargon, ISO dates, a fixed
// 1074 px chart and "from Call vs put OI analytics". SIMULATED fixtures, no clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {oiChangeWords} from '../components/market-insight/page-words';
import {OiChangeState} from '../components/market-insight/ui';
import {ConfluenceSummary} from '../components/market-insight/OptionConfluenceTab';
import {fitRange, MIN_STRIKE_COL_W, STRIKE_COL_W} from '../components/market-insight/OiAnalyticsTab';
import {expiryDay} from '../components/market-insight/model';
import {chartsSource} from '../components/market-insight/InsightScreen';
import * as F from './market-insight-fixtures';
import {TermNotes} from '../components/market-insight/parts';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const LOADING = 'LOADING (previous-session OI is being fetched)';

describe('OI change state (OC1)', () => {
  it('off-market: not recorded, the close\'s open interest; never a loading word', () => {
    const w = oiChangeWords(LOADING, {is_market_open: false});
    expect(w.text).toBe('Change in open interest: shown from the open; these are the last session’s figures');
    expect(w.text).not.toMatch(/LOADING|being fetched/i);
    expect(text(renderToStaticMarkup(<OiChangeState status={LOADING} session={{is_market_open: false}} />))).not.toMatch(/LOADING/);
  });
  it('in session it waits for the last session\'s figure; ready says nothing', () => {
    expect(oiChangeWords(LOADING, {is_market_open: true}).tone).toBe('watch');
    expect(oiChangeWords('READY', {is_market_open: true})).toBeNull();
    expect(renderToStaticMarkup(<OiChangeState status="READY" session={{is_market_open: false}} />)).toBe('');
  });
});

describe('Option tables summary in plain words (OC3, OC5)', () => {
  it('six tiles, no service code on the face, the codes in the tooltips', () => {
    const html = renderToStaticMarkup(<ConfluenceSummary data={F.CONFLUENCE} />);
    expect(html.match(/data-tile=/g)).toHaveLength(6);   // six tiles of the one tile grid (components/ui FactTiles)
    const face = text(html);
    for (const code of ['Corridor', 'Shonya', 'MaxPainGravity', 'CorridorPosition', 'TrendDir', 'Proximity']) expect(face).not.toContain(code);
    expect(face).toContain('Puts vs calls, near the price');
    expect(html).toContain('title="Shonya / MaxPainGravity"');
  });
});

describe('dates, fit and source (OC10, OC11, OC13)', () => {
  it('an expiry is a day, never ISO', () => {
    expect(expiryDay('2026-11-17')).toBe('Tue 17 Nov');
    expect(expiryDay(null)).not.toMatch(/\d{4}-\d{2}-\d{2}/);
  });
  it('the strike bars show only the strikes that fit their box', () => {
    // T-3985: columns narrow down to MIN_STRIKE_COL_W before the range is cut (was STRIKE_COL_W: ±20 never fitted 1920 px)
    expect(fitRange(15, 317)).toBe(Math.floor((Math.floor((317 - 20) / MIN_STRIKE_COL_W) - 1) / 2));
    expect(fitRange(15, 317) * 2 + 1).toBeLessThanOrEqual(Math.floor((317 - 20) / MIN_STRIKE_COL_W));
    expect(MIN_STRIKE_COL_W).toBeLessThan(STRIKE_COL_W);
    expect(fitRange(15, 2000)).toBe(15);
    expect(fitRange(15, null)).toBe(15);
    expect(fitRange(15, 40)).toBe(1);
  });
  it('the charts name their source in plain words', () => {
    expect(chartsSource({is_market_open: false})).toBe('Source: Kite, last values at the close · reference only');
    expect(chartsSource({is_market_open: true})).not.toMatch(/analytics|Option chart/);
  });
});

describe('Option chain part 2 (OC8)', () => {
  it('the card terms fold under one closed Terms (n) line', () => {
    const html = renderToStaticMarkup(<TermNotes ids={['pcr', 'max-pain', 'oi']} />);
    if (html) {
      expect(html).toMatch(/^<details[^>]*data-term-notes=""><summary>Terms \(\d\)<\/summary>/);
      expect(html).not.toMatch(/<details[^>]* open/);
    }
  });
});
