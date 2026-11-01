import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import IdeaTypeResults from '../components/personal/IdeaTypeResults.jsx';
import Performance from '../components/personal/Performance.jsx';
import { ideaTypeRows } from '../components/personal/idea-types.js';

// T-2512: Trades › History "Results by idea type". SIMULATED rows in the Tracker's analytics `by_idea_type` shape.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const BODY = {
  trades: 6, not_checked: 1,
  rows: [
    { kind: 'IDEA', idea_type: 'INTRADAY_BREAKOUT', trades: 2, wins: 1, losses: 1, net_pnl: 900, n_unpriced: 0 },
    { kind: 'IDEA', idea_type: 'VWAP_RECLAIM', trades: 1, wins: 1, losses: 0, net_pnl: 500, n_unpriced: 0 },
    { kind: 'OWN_CALL', idea_type: null, trades: 2, wins: 0, losses: 1, net_pnl: -900, n_unpriced: 1 },
  ],
};

describe('Results by idea type', () => {
  it('shows the net per idea type with plain names and labels Own call', () => {
    const html = renderToStaticMarkup(<IdeaTypeResults byIdeaType={BODY} />);
    const t = text(html);
    expect(t).toContain('Results by idea type');
    expect(t).toContain('Intraday breakout');
    expect(t).toContain('Vwap reclaim');
    expect(t).toContain('Own call');
    expect(t).toContain('1 of 2');
    expect(t).toContain('1 without a known result');
    expect(t).toContain('1 trade not matched to the ideas yet');
    expect(html).toContain('data-own-call="true"');
    // no codes and no internal words on the card face
    expect(t).not.toMatch(/INTRADAY_BREAKOUT|VWAP_RECLAIM|OWN_CALL|family|idea_type/i);
    const rows = ideaTypeRows(BODY).rows;
    expect(rows.map(r => r.name)).toEqual(['Intraday breakout', 'Vwap reclaim', 'Own call']);
    expect(rows.map(r => r.tone)).toEqual(['up', 'up', 'down']);
  });

  it('has an honest empty state and says when the figure was not sent', () => {
    expect(text(renderToStaticMarkup(<IdeaTypeResults byIdeaType={{ rows: [], not_checked: 0, trades: 0 }} />)))
      .toMatch(/No closed trades in this period Each trade you close adds to its idea type here/);
    expect(text(renderToStaticMarkup(<IdeaTypeResults byIdeaType={undefined} />)))
      .toMatch(/Not available the trades service did not send results by idea type/);
    expect(ideaTypeRows({ rows: [{ kind: 'IDEA', idea_type: 'X', trades: 1, wins: 0, losses: 0, net_pnl: null, n_unpriced: 1 }] }).rows[0].net)
      .toBe('unknown');
  });

  it('is a card of History › Performance', () => {
    const data = { overview: {}, equity: [], calendar: [], coverage: {}, period: { from: '2026-10-01', to: '2026-10-31' }, by_idea_type: BODY };
    const html = renderToStaticMarkup(<Performance data={data} period="month" trades={[]} initialCharts={{ equity: false }} noCharts />);
    expect(html).toContain('data-testid="idea-type-results"');
    expect(text(html)).toContain('Own call');
  });
});
