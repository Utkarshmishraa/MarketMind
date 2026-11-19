// T-4144 (live 19 Nov 2026, Chrome at 1707 px): Home 'Sectors · NIFTY 500' broke its names into 3-4 letter lines
// ('Fina ncial s', 'Capit al Good s') and an empty band sat under Biggest moves. Causes: the name's grid track had a
// floor of 0 and the card body breaks words, so a narrow column crushed the name; and a block card kept the page
// grid's top alignment inside a flex column, which made it as narrow as its content, while the column's spare height
// went to the last card (the moves lists, which cannot use it). Behaviour through the rules, no pixels: the name's
// floor is its content, a name is never split inside a word, every row uses the list's tracks, a card fills its
// column, and the day chart takes a column's spare height. Fails on the old sheet.
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {SectorBars} from '../components/dashboard/parts.jsx';

const css = readFileSync(fileURLToPath(new URL('../components/dashboard/Dashboard.module.css', import.meta.url)), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const rule = sel => css.match(new RegExp(`(?:^|\\})\\s*${sel.replace(/[.[\]()'=>:]/g, '\\$&')}\\s*\\{([^}]*)\\}`))?.[1] ?? '';
const columns = sel => (rule(sel).match(/grid-template-columns:\s*([^;]+)/)?.[1] ?? '').trim();

describe('T-4144 a sector name takes the width it needs', () => {
  it('the name is the first cell of each row, whole', () => {
    const html = renderToStaticMarkup(<SectorBars sectors={[{name: 'Financial Services', avg: 0.78, count: 91}, {name: 'Capital Goods', avg: -0.4, count: 44}]} />);
    expect(html).toMatch(/<li[^>]*><span[^>]*>Financials<\/span>/);
    expect(html).toMatch(/<li[^>]*><span[^>]*>Capital Goods<\/span>/);
  });
  it('the name track is never narrower than its content, and takes its full width before the bar', () => {
    const tracks = columns('.sectorBars');
    expect(tracks).not.toMatch(/^minmax\(0\b/);                      // the old floor of 0: a narrow column crushed the name
    expect(tracks).toMatch(/^minmax\(min-content, max-content\)/);   // never under its longest word; its whole width when there is room
    expect(tracks).toMatch(/1fr\)$/);                                // the bar is the one flexible track: it takes what is left
    expect(tracks.match(/fr\b/g)).toHaveLength(1);
  });
  it('every row uses the list\'s tracks, so the moves line up whatever the names', () => {
    expect(columns('.sectorBars li')).toBe('subgrid');
    expect(rule('.sectorBars li')).toMatch(/grid-column:\s*1 \/ -1/);
  });
  it('a name wraps between its words only, never inside one', () => {
    expect(rule('.secName')).toMatch(/overflow-wrap:\s*normal/);
    expect(rule('.secName')).not.toMatch(/word-break|anywhere|ellipsis/);
    expect(rule('.sideCols > div')).toMatch(/min-width:\s*min-content/);   // two lists that do not fit stack instead of squeezing
  });
});

describe('T-4144 no hole in the index block', () => {
  it('a card fills its column\'s width', () => {
    expect(rule('.focusCol > :global(.ui-card)')).toMatch(/align-self:\s*stretch/);
  });
  it('the day chart takes its column\'s spare height; the lists under it keep their own', () => {
    expect(rule(".focusCol > :global(.ui-card[data-card='index-today'])")).toMatch(/flex:\s*1 1 auto/);
    expect(rule(".focusCol:has(> :global(.ui-card[data-card='index-today'])) > :global(.ui-card:last-child:not([data-card='index-today']))")).toMatch(/flex:\s*0 0 auto/);
    expect(rule('.focusCol > :global(.ui-card:last-child)')).toMatch(/flex:\s*1 1 auto/);   // a column without the chart still ends flush
  });
});
