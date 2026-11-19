// T-4006 part 3 (live 19 Nov 2026): BANKEX, Fin NIFTY and NIFTY Next 50 looked like silence while their option ideas were
// cut for a quote that did not change. The served view carries one line per such index (`thin_indices`); Index options
// draws them, for the chosen index only when one is chosen, and no other kind does. A view with none draws nothing.
// Fails on the old code: no such export and no such line. Fixed data, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import KindSwitcher from '../components/desk/KindSwitcher.jsx';
import {kindCatalogue, thinLines} from '../components/desk/kinds.js';

const BANKEX = "BANKEX: this index's options are too thin today. 3 of its option ideas were not alerted because a contract's quote had not changed (latest at 13:02).";
const NXT = "NIFTY Next 50: this index's options are too thin today. 1 of its option ideas were not alerted because a contract's quote had not changed (latest at 12:17).";
const BODY = {thin_indices: [{underlying: 'BANKEX', label: 'BANKEX', n: 3, text: BANKEX}, {underlying: 'NIFTYNXT50', label: 'NIFTY Next 50', n: 1, text: NXT}]};
const CAT = kindCatalogue({});
const draw = (kind, under = 'all') => renderToStaticMarkup(<KindSwitcher sections={[{id: 'watch', rows: []}]} catalogue={CAT} kind={kind}
  under={under} onChoose={() => {}} thin={thinLines(BODY, kind, under)} />);

describe('the thin-index line', () => {
  it('Index options says it once per index, in the served words', () => {
    expect(thinLines(BODY, 'index_options').map(t => t.text)).toEqual([BANKEX, NXT]);
    const html = draw('index_options');
    expect(html).toContain('data-testid="desk-thin-indices"');
    expect(html).toContain('BANKEX: this index&#x27;s options are too thin today.');
    expect(html).toContain('NIFTY Next 50: this index&#x27;s options are too thin today.');
  });

  it('a chosen index shows its own line only; other kinds show none', () => {
    expect(thinLines(BODY, 'index_options', 'BANKEX').map(t => t.id)).toEqual(['BANKEX']);
    expect(thinLines(BODY, 'index_options', 'FINNIFTY')).toEqual([]);
    for (const kind of ['stock_options', 'stocks', 'strategies', 'all']) expect(thinLines(BODY, kind)).toEqual([]);
    expect(draw('stock_options')).not.toContain('too thin');
  });

  it('a view that served none, or an older one, draws no line and no empty box', () => {
    expect(thinLines({}, 'index_options')).toEqual([]);
    expect(thinLines({thin_indices: [{underlying: 'BANKEX', text: ''}, null]}, 'index_options')).toEqual([]);
    expect(renderToStaticMarkup(<KindSwitcher sections={[{id: 'watch', rows: []}]} catalogue={CAT} kind="index_options" onChoose={() => {}} />))
      .not.toContain('desk-thin-indices');
  });
});
