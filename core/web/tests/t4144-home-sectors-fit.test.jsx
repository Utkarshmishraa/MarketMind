// T-4144 (live 19 Nov 2026, Chrome at 1707 px): Home 'Sectors · NIFTY 500' broke its names into 3-4 letter lines
// ('Fina ncial s', 'Capit al Good s') and an empty band sat under Biggest moves. Causes: the name's grid track had a
// floor of 0 and the card body breaks words, so a narrow column crushed the name; and a block card kept the page
// grid's top alignment inside a flex column, which made it as narrow as its content, while the column's spare height
// went to the last card (the moves lists, which cannot use it). Behaviour through the rules, no pixels: the name's
// floor is its content and it takes the larger share of the free width, a name is never split inside a word, a card fills its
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
  it('the name track is never narrower than its content, and takes the larger share of the free width', () => {
    const tracks = columns('.sectorBars li');
    expect(tracks).not.toMatch(/^minmax\(0\b/);            // the old floor of 0: a narrow list crushed the name
    expect(tracks).toMatch(/^minmax\(min-content, /);      // never under its longest word
    const [name, bar] = [/^minmax\(min-content, (\d+)fr\)/.exec(tracks)?.[1], /minmax\([^)]*, (\d+)fr\)$/.exec(tracks)?.[1]].map(Number);
    expect(name).toBeGreaterThan(bar);                     // the words get the room first, the bar stays the small part
  });
  it('the move and the count keep their own width, so the moves stay lined up', () => {
    expect(columns('.sectorBars li')).toMatch(/\) max-content minmax\(3ch, max-content\) /);
    expect(rule('.sectorBars li')).toMatch(/white-space:\s*nowrap/);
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
