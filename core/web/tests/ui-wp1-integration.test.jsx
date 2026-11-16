// @vitest-environment node
// UI WP-1 integration (owner 16 Nov 2026, after WP-2 and WP-3): the gaps the page builders hit in the shared pieces.
// The shared Chip passes title and data-* through (the raw ui-chip spans are gone from Trades, Holdings, Research and
// Paper); a research pick's chip says Research, never Modelled; the drawer's provenance line is in words; one day picker
// shows the day in the app's words; a phone shows bp.phone.kpis KPI tiles; the account selector names its accounts; and
// a stock only mentioned in a list article is "also mentioned in" on News and Home, never its story. Fails on the old
// code: none of these existed.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {Chip} from '../components/ui/StateLine';
import {provenanceChip} from '../lib/ui-core/provenance.js';
import {ProvenanceLine} from '../components/ui/CardGrid';
import DayInput, {dayInWords} from '../components/ui/DayInput';
import {kpisShown} from '../components/ui/KpiStrip';
import {buttonWords} from '../components/ui/AccountSelector';
import {LAYOUT} from '../lib/ui-layout.js';
import {storiesMentioning, storyMentions} from '../lib/story-match.js';
import {mapStory} from '../components/ai/news/model';
import {groupBySymbol} from '../components/ai/news/priority';
import {newsCountWords} from '../components/dashboard/template.js';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

describe('the shared chip and provenance', () => {
  it('Chip passes title and data attributes through', () => {
    const html = renderToStaticMarkup(<Chip tone="ok" title="Full words" data-testid="x" data-account="a">Word</Chip>);
    expect(html).toBe('<span class="ui-chip" data-tone="ok" data-testid="x" data-account="a" title="Full words">Word</span>');
  });

  it('no raw ui-chip span remains in the Trades, Holdings, Research and Paper pages', () => {
    const files = d => fs.readdirSync(d, {withFileTypes: true}).flatMap(e => (e.isDirectory() ? files(path.join(d, e.name)) : [path.join(d, e.name)]));
    for (const dir of ['trades', 'portfolio', 'backtesting', 'paper-ledger']) {
      for (const f of files(path.join(WEB, 'components', dir)).filter(x => /\.jsx$/.test(x))) {
        expect(fs.readFileSync(f, 'utf8'), f).not.toMatch(/<(span|small)[^>]*className="ui-chip"/);
      }
    }
  });

  it('a research pick says Research; the drawer line is the chip word, the stored label its tooltip', () => {
    expect(provenanceChip('RESEARCH').word).toBe('Research');
    expect(provenanceChip('RESEARCH / SIMULATED').word).toBe('Modelled');
    const html = renderToStaticMarkup(<ProvenanceLine label="MODELLED / SYNTHETIC" />);
    expect(html).toMatch(/title="MODELLED \/ SYNTHETIC">Modelled</);
  });
});

describe('one day picker, phone KPIs, account words', () => {
  it('the day picker shows the day in the app words', () => {
    expect(dayInWords('2026-10-17')).toBe('Sat 17 Oct');
    expect(renderToStaticMarkup(<DayInput label="From" value="2026-11-13" onChange={() => {}} />)).toContain('>Fri 13 Nov<');
  });

  it('a phone shows bp.phone.kpiTiles tiles, the rest behind the last one', () => {
    expect(kpisShown(true, 2, 6)).toBe(LAYOUT.bp.phone.kpiTiles);
    expect(LAYOUT.bp.phone.kpiTiles).toBeLessThan(6);
  });

  it('the account selector names accounts, never a bare letter', () => {
    const choices = [{letter: 'a', label: 'Account A'}, {letter: 'b', label: 'Account B (main)'}];
    expect(['a', 'b', 'both'].map(k => buttonWords(k, choices))).toEqual(['Account A', 'Account B', 'Both accounts']);
  });
});

describe('also mentioned in: a list article is never a stock’s story', () => {
  const NOW = Date.parse('2026-11-16T06:00:00Z');
  const raw = [{id: 'l', title: 'SIMULATED PNB among 4 stocks to watch', url: 'https://x.test/l', publishedAt: '2026-11-16T05:00:00Z',
    tickers: ['PNB'], mentions: ['FEDERALBNK', 'KOTAKBANK', 'PNB']},
    {id: 'k', title: 'SIMULATED Kotak results', url: 'https://x.test/k', publishedAt: '2026-11-16T04:00:00Z', tickers: ['KOTAKBANK']}];

  it('the one rule: mentions exclude the story own symbols', () => {
    expect(storyMentions(raw[0])).toEqual(['FEDERALBNK', 'KOTAKBANK']);
    expect([...storiesMentioning(raw, ['FEDERALBNK']).keys()]).toEqual(['FEDERALBNK']);
  });

  it('News: a stock of yours only mentioned gets an also-mentioned row, never the story as its own', () => {
    const view = groupBySymbol(raw.map(r => mapStory(r, NOW)), {holdings: ['FEDERALBNK', 'KOTAKBANK']});
    const fed = [...view.mine, ...view.other].find(r => r.symbol === 'FEDERALBNK');
    expect(fed.stories).toEqual([]);
    expect(fed.alsoIn.map(s => s.title)).toEqual(['SIMULATED PNB among 4 stocks to watch']);
    const kotak = [...view.mine, ...view.other].find(r => r.symbol === 'KOTAKBANK');
    expect(kotak.stories.map(s => s.title)).toEqual(['SIMULATED Kotak results']);
  });

  it('Home: the news tile says the list articles apart from the stories it counts', () => {
    expect(newsCountWords({symbols: ['X'], named: ['KOTAKBANK'], onTrades: 0, onIdeas: 1, alsoIn: 1}))
      .toBe('KOTAKBANK · 0 on open trades, 1 on trade ideas · also mentioned in 1 list article');
  });
});
