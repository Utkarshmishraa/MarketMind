// T-2428 (kept browser spec t1666 on Market insight · NIFTY: two `.ui-drawer` in the page at once): the research page is
// two page templates (the options tool, then the research details), and every template's drawer scope drew its own
// closed drawer. A scope inside a page scope now leaves the closed drawer to it: the page holds ONE `.ui-drawer`
// (T-1666). Server render, no browser; fails on the old Drawer.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import PageLayout from '../components/ui/PageLayout';
import {DrawerProvider} from '../components/ui/Drawer';

const drawers = html => (html.match(/class="ui-drawer"/g) || []).length;
const cards = id => [{id, title: `Card ${id}`, body: <p>{id}</p>}];

describe('T-2428 one closed drawer per page', () => {
  it('a page alone draws its closed drawer', () => {
    expect(drawers(renderToStaticMarkup(<PageLayout label="One" cards={cards('a')} />))).toBe(1);
  });
  it('two templates under one page scope draw one closed drawer, not one each', () => {
    const html = renderToStaticMarkup(<DrawerProvider><PageLayout label="Options" cards={cards('a')} /><PageLayout label="More" cards={cards('b')} /></DrawerProvider>);
    expect(drawers(html)).toBe(1);
  });
  it('the shell scope (idle off) still lets its page draw the closed drawer', () => {
    const html = renderToStaticMarkup(<DrawerProvider idle={false}><PageLayout label="Page" cards={cards('a')} /></DrawerProvider>);
    expect(drawers(html)).toBe(1);
  });
});
