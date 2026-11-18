// @vitest-environment node
// T-2498 (security audit 31 Oct): a link address that comes from outside (news feeds, library documents, citations)
// becomes an href only when it is an absolute http(s) address; React 18 still renders a `javascript:` href. One rule
// (lib/safe-url.ts) for every screen; fixture data only.
import {readFileSync, readdirSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {safeHttpUrl} from '../lib/safe-url';
import {holdingsViewCards} from '../components/portfolio/holdings-cards';
import {mapStory} from '../components/ai/news/model';

const HOSTILE = ['javascript:alert(1)', 'JaVaScRiPt:alert(1)', ' javascript:alert(1)', 'data:text/html,<script>1</script>',
  'vbscript:x', '//evil.test/x', '/relative', '', null, undefined, 42];

// an href from a value already checked upstream: the News page's StoryView.url is mapStory's safeHttpUrl (tested below),
// KITE_TOKEN is a constant
const CHECKED_UPSTREAM = new Set(['NewsBoard.tsx: href={story.url}', 'KiteSection.jsx: href={KITE_TOKEN.url}']);

function sources(directory) {
  return readdirSync(directory, {withFileTypes: true}).flatMap((entry) => {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) return sources(full);
    return /\.(jsx?|tsx?)$/.test(entry.name) ? [full] : [];
  });
}

describe('outside link addresses', () => {
  it('keeps http(s) addresses and refuses every other scheme or a relative address', () => {
    expect(safeHttpUrl('https://economictimes.indiatimes.com/a?b=1')).toBe('https://economictimes.indiatimes.com/a?b=1');
    expect(safeHttpUrl('http://x.test/y')).toBe('http://x.test/y');
    for (const value of HOSTILE) expect(safeHttpUrl(value), String(value)).toBe(null);
  });

  it('draws a hostile news link on Holdings as plain text', () => {
    const view = {holdings: [{symbol: 'SIMCO'}], actNow: [], watch: [], sectorsKnown: false, sectors: [], excluded: 0,
      concentration: {largest: null, topThreePct: null, perStock: []},
      withNews: [{symbol: 'SIMCO', news: [{title: 'SIMULATED story', url: 'javascript:alert(1)'}, {title: 'Good', url: 'https://x.test/a'}]}]};
    const card = holdingsViewCards(view, {showRupees: false, kiteAt: null}).find((c) => c.id === 'hold-news');
    const html = renderToStaticMarkup(card.body);
    expect(html).toContain('SIMULATED story');
    expect(html).not.toMatch(/javascript:/i);
    expect(html).toContain('href="https://x.test/a"');
  });

  it('maps a hostile story link on the News page to no link', () => {
    expect(mapStory({id: 'a', title: 'SIMULATED', url: 'javascript:alert(1)', publishedAt: '', tickers: [], region: 'IN'}, 0).url).toBe(null);
  });

  it('never puts a raw outside .url into an href (every screen goes through safeHttpUrl)', () => {
    const raw = sources(path.resolve(__dirname, '..', 'components'))
      .flatMap((file) => (readFileSync(file, 'utf8').match(/href=\{[\w?.]+\.url\}/g) || []).map((m) => `${path.basename(file)}: ${m}`))
      .filter((line) => !CHECKED_UPSTREAM.has(line));
    expect(raw).toEqual([]);
  });
});
