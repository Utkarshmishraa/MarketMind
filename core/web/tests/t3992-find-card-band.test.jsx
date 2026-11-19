// T-3992 (live 17 Nov 2026: 'Find a contract' held a ~200 px empty band, its tool buttons pushed to the bottom; measured
// again 19 Nov at 375 px: the empty search form was 220 px tall). Root cause: the research page's contract search is a
// row item (.search flex: 1 1 220px, beside the index row); drawn inside the card's tools column its flex basis became
// its height. Fails on the old code: the tools column let its parts grow. Behaviour only, no layout values.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {optionsScreen} from '../components/market-insight/InsightScreen.jsx';
import * as F from './market-insight-fixtures.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = rel => readFileSync(path.resolve(here, '..', rel), 'utf8');
const noop = () => {};

describe('Find a contract: every part as tall as its content', () => {
  it('the search sits directly in the tools column, and the column never stretches its parts', () => {
    const {cards} = optionsScreen({symbol: 'NIFTY', symbols: ['NIFTY'], pair: 'NIFTY', q: 'q1', strike: null, now: F.NOW, renderers: FIXTURE_RENDERERS,
      ui: {bandWhy: '', aWhy: false, term: '', learn: false}, data: SCREEN_DATA, placed: true, actions: new Proxy({}, {get: () => noop}),
      find: <form role="search" data-probe="" />, shellSession: null});
    const html = renderWithQuery(<>{cards.find(c => c.id === 'find').body}</>);
    expect(html).toMatch(/data-testid="mi-tools"[^>]*><form[^>]*data-probe/);
    const css = read('components/market-insight/InsightScreen.module.css');
    expect(css).toMatch(/\.cardTools \{[^}]*flex-direction: column/);
    expect(css).toMatch(/\.cardTools\.cardTools > \* \{[^}]*flex: none/);
  });
});
