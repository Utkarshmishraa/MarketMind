// Owner 19 Nov 2026 ("model them and refine so it can provide details of the edge %"): the Ideas card's Past results shows the setup's
// edge record, the table's own sentence as the server worded it (core ideas/edge_record.py), labelled research; a setup with no table row
// says there is no record and never a grade. Fixed SIMULATED card bodies; no pixels. Fails on the old code: the card drew no edge line.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {PastBody} from '../components/desk/case/CaseCards';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const BASE = {id: 'past', title: 'Past results', tone: 'ok', text: 'Backtest (managed exit): makes +410 / lot after costs',
  rows: [{key: 'figure', label: 'Verdict', value: 'Backtest +410/lot', sub: '', tone: 'ok'}]};
const SENTENCE = 'Our record for this setup: 466 trades, win 52 %, edge +16.8 % of the risk per trade (95 % range +7.8 to +26.6). Grade: small edge (not proven). Measured on past data, not a promise.';

describe('the edge record on the Past results card', () => {
  it('shows the served sentence, its grade and the research label', () => {
    const html = render(<PastBody card={{...BASE, edge: {state: 'OK', text: SENTENCE, grade: 'small edge', n: 466, label: 'Measured on the stored backtest'}}} />);
    expect(text(html)).toContain(SENTENCE);
    expect(text(html)).toContain('Research, UNCALIBRATED.');
    expect(html).toContain('data-testid="edge-record"');
    expect(html).toContain('data-grade="small edge"');
  });
  it('a setup with no record says so and carries no grade', () => {
    const html = render(<PastBody card={{...BASE, edge: {state: 'NO_RECORD', text: 'No backtest record for this setup yet.', grade: null, n: 0, label: 'x'}}} />);
    expect(text(html)).toContain('No backtest record for this setup yet.');
    expect(html).toContain('data-grade=""');
    expect(text(html)).not.toContain('UNCALIBRATED');
  });
  it('a card without the block (an older read) draws no edge line', () => {
    expect(render(<PastBody card={BASE} />)).not.toContain('edge-record');
  });
});
