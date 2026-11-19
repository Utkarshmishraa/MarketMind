// T-2580: at 1920 px the strip's index row scrolled (it needed 1,152 px, it got 788): each index carried its own age
// cell. Now the row has ONE shared age; each index keeps its own age in its title, and an index whose stale age lags the
// others by more than the stale limit (lib/ui-core/age.js ageOf, the one freshness rule) is marked with its own age.
// The gaps and widths come from layout.json ticker (generated into ui-tokens.css). Fixed clock, mocked status, no
// network, no pixels. Old code: one age cell per index, no shared age element, a hard-coded 9 px index gap.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/system', useRouter: () => ({push: () => {}})}));

import MarketPanel from '../components/shell/MarketPanel.jsx';
import {indicesView, shortIndexName} from '../components/shell/market-panel.js';
import {LAYOUT} from '../lib/ui-layout.js';
import {INDEX_LIST, indexShortName} from '../lib/indices.js';

const NOW = Date.parse('2026-10-29T11:00:00+05:30');
const ago = (s) => new Date(NOW - s * 1000).toISOString();
const body = (ages) => ({
  indices: [['NIFTY', 22687.65, -0.54], ['BANKNIFTY', 54925.7, 0.09], ['FINNIFTY', 24012.1, 0.12], ['MIDCPNIFTY', 12011.4, -0.2]]
    .map(([symbol, last, percent_change], i) => ({symbol, last, percent_change, timestamp: ago(ages[i])})),
  vix: {current: 15.76, percent_change: 0.51}, orchestrator: {observed_at: ago(ages[4])}});
const status = (ages) => ({indices: body(ages), context: {staleSeconds: 60}});
const table = (html) => html.slice(html.indexOf('data-testid="market-indices"'), html.indexOf('</table>'));

describe('T-2580 the index row has one shared data age', () => {
  it('one age element for the row, none per index; each index keeps its own age in its title', () => {
    const html = renderToStaticMarkup(<MarketPanel status={status([3, 5, 7, 4, 2])} now={NOW} risk={null} />);
    const rows = table(html);
    expect(rows.match(/data-testid="market-age"/g)).toHaveLength(1);
    expect(rows.match(/<tr[^>]*data-index=/g)).toHaveLength(INDEX_LIST.length + 1);
    // the shared age is the oldest of the indices that agree; no index row draws an age cell of its own
    expect(rows).toMatch(/<tr[^>]*data-testid="market-age"[^>]*>.*?>7 s<\/span><\/td><\/tr>/);
    for (const tr of rows.match(/<tr[^>]*data-index=[^>]*>.*?<\/tr>/g)) expect(tr).not.toMatch(/class="[^"]*age/);
    expect(rows).toMatch(/<tr data-index="Bank NIFTY"[^>]*title="[^"]*price age 5 s"/);
    expect(rows).toMatch(/<tr data-index="India VIX"[^>]*title="[^"]*price age 2 s"/);
    expect(rows).toMatch(/data-testid="market-age"[^>]*title="Index prices 7 s old · each index: NIFTY 50 3 s · Bank NIFTY 5 s · Fin NIFTY 7 s · Midcap NIFTY 4 s · India VIX 2 s"/);
  });

  it('an index that lags the others by more than the stale limit is marked with its own age; the shared age stays the others\'', () => {
    const v = indicesView(status([3, 180, 4, 5, 2]), NOW, {id: 'SESSION'});
    expect(v.rows.filter((r) => r.marked).map((r) => r.name)).toEqual(['Bank NIFTY']);
    expect(v.age).toMatchObject({text: '5 s', state: 'fresh'});
    const html = table(renderToStaticMarkup(<MarketPanel status={status([3, 180, 4, 5, 2])} now={NOW} risk={null} />));
    expect(html).toMatch(/<tr data-index="Bank NIFTY" data-age-state="stale"[^>]*>.*data-marked="true"[^>]*><span[^>]*>3 min<\/span>/);
    expect(html.match(/data-marked="true"/g)).toHaveLength(1);
    // every index equally old: nothing is marked, the shared age itself says how old (amber)
    const old = indicesView(status([120, 121, 122, 120, 121]), NOW, {id: 'SESSION'});
    expect(old.rows.some((r) => r.marked)).toBe(false);
    expect(old.age).toMatchObject({text: '2 min', state: 'stale', tone: 'act'});
    // closed: one "close" for the row, nothing marked
    expect(indicesView(status([3, 9000, 4, 5, 2]), NOW, {id: 'CLOSED'}).age).toMatchObject({text: 'close', state: 'closed'});
    expect(indicesView({indices: null}, NOW, null).age).toMatchObject({text: '—', state: 'unavailable'});
  });

  it('the index gap and the cell widths come from layout.json ticker; the row wraps and never moves (T-2767)', () => {
    const tokens = readFileSync(new URL('../app/ui-tokens.css', import.meta.url), 'utf8');
    const css = readFileSync(new URL('../components/shell/Shell.module.css', import.meta.url), 'utf8');
    expect(tokens).toContain(`--ticker-index-gap: ${LAYOUT.ticker.indexGap}px;`);
    // T-2767 (T-2764 hand-back: the row wraps, so the moving loop was never reached): no loop settings, no animation,
    // one copy of the rows (old code: pxPerSec / gap / minSeconds, a marquee keyframe and a hidden second copy)
    expect(Object.keys(LAYOUT.ticker)).not.toEqual(expect.arrayContaining(['pxPerSec']));
    expect([LAYOUT.ticker.gap, LAYOUT.ticker.minSeconds]).toEqual([undefined, undefined]);
    expect(css).not.toMatch(/@keyframes ticker|data-ticker|--ticker-gap/);
    const html = renderToStaticMarkup(<MarketPanel status={status([3, 5, 7, 4, 2])} now={NOW} risk={null} />);
    expect(html.match(/data-testid="market-indices"/g)).toHaveLength(1);
    expect(html).not.toMatch(/data-copy|data-ticker/);
    expect(tokens).toContain(`--ticker-age-w: ${LAYOUT.ticker.cellCh.age}ch;`);
    // T-3380: the stylesheet reads the two tokens (not one exact rule text); the wrap is measured by t1170-shell-fit
    expect(css).toMatch(/\.mktTable, \.mktTable tbody \{[^}]*var\(--ticker-index-gap\)/);
    expect(css).toMatch(/\.mktTable td\.age \{[^}]*min-width: var\(--ticker-age-w\)/);
  });
});

describe('T-2580 the strip shows short plain index names; the full name is the title and the accessible name', () => {
  it('each index by its layout.json ticker.shortNames name; a symbol not listed keeps its full name', () => {
    const v = indicesView(status([3, 5, 7, 4, 2]), NOW, {id: 'SESSION'});
    expect(v.rows.map((r) => r.name)).toEqual([...INDEX_LIST.map((i) => i.label), 'India VIX']);
    // T-3813: each index's one short name (lib/indices.js indexShortName: layout.json ticker.shortNames spelled as the display name)
    expect(v.rows.slice(0, -1).map((r) => r.short)).toEqual(INDEX_LIST.map((i) => indexShortName(i.symbol)));
    expect(v.rows.map((r) => r.short)).toEqual(['NIFTY', 'Bank NIFTY', 'Fin NIFTY', 'Midcap NIFTY', 'NIFTY Next 50', 'SENSEX', 'BANKEX', 'NIFTY FPI 150', 'SENSEX 50', 'VIX']);
    expect(shortIndexName('NIFTYIT', 'NIFTY IT')).toBe('NIFTY IT');
    const rows = table(renderToStaticMarkup(<MarketPanel status={status([3, 5, 7, 4, 2])} now={NOW} risk={null} />));
    // T-4187: an index name is a link to that index's chart, named by the index; VIX has no chart link
    expect(rows).toMatch(/<tr data-index="Bank NIFTY"[^>]*title="Bank NIFTY · [^"]*"><th scope="row"><a [^>]*aria-label="Bank NIFTY chart"[^>]*href="\/charts\?symbol=BANKNIFTY">Bank NIFTY<\/a><\/th>/);
    expect(rows).toMatch(/<tr data-index="India VIX"[^>]*title="India VIX · [^"]*"><th scope="row" aria-label="India VIX">VIX<\/th>/);
  });
});

describe('T-4187 the strip names match the chips and each index opens its chart', () => {
  it('every index of the list is a link to /charts?symbol=<symbol> in the chip spelling; India VIX is plain text', () => {
    const html = renderToStaticMarkup(<MarketPanel status={status([3, 5, 7, 4, 2])} now={NOW} risk={null} />);
    for (const i of INDEX_LIST) {
      const m = new RegExp(`<a [^>]*href="/charts[?]symbol=${i.symbol}">([^<]*)</a>`).exec(html);
      expect(m, i.symbol).not.toBeNull();
      expect(m[1]).toBe(i.symbol === 'NIFTY' ? 'NIFTY' : i.label);   // 'Midcap NIFTY', 'NIFTY Next 50': the chips' own name (NIFTY 50 stays NIFTY, as it is spoken)
    }
    expect(html).toMatch(/<th scope="row" aria-label="India VIX">VIX<\/th>/);
  });
});
