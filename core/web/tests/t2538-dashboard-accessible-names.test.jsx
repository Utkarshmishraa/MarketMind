import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {IndexToday, HeatControls, MoversBody} from '../components/dashboard/parts.jsx';
const noop = () => {};
const names = html => {
  for (const m of html.matchAll(/<(button|a|input|select)\b([^>]*)(?:>([\s\S]*?)<\/\1>|\/?>)/g)) {
    const label = m[2].match(/aria-label="([^"]+)"/)?.[1];
    const text = (m[3] || '').replace(/<[^>]+>/g, '').trim();
    expect(Boolean(label || /[a-zA-Z0-9]/.test(text)), m[0]).toBe(true);
  }
};
describe('Dashboard control names', () => {
  it('names the index in its heatmap button so repeated controls are distinguishable', () => {
    for (const symbol of ['NIFTY 50', 'NIFTY BANK']) {
      const html = renderToStaticMarkup(<IndexToday row={{symbol, provider: symbol}} phase={{id: 'LIVE'}} spark={[]} can selected={false} onSelect={noop} />);
      names(html);
      // the spoken name holds the visible words (WCAG 2.5.3 label in name) and the index, so the buttons differ
      expect(html).toContain(`aria-label="${symbol}: show its companies"`);
    }
  });
  it('names heatmap and mover controls on empty fixtures', () => {
    names(renderToStaticMarkup(<HeatControls mode="sector" onMode={noop} choices={[]} more={[]} selected="NIFTY 50" onSelect={noop} />));
    names(renderToStaticMarkup(<MoversBody lists={{rising: [], falling: []}} basis="prev" onBasis={noop} onOpen={noop} />));
  });
});
