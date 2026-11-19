// T-3972 slice: the open row's "Last alert" line leads with the next action the service read from the plan the row holds
// ("Book part. Move the stop to 101.00."), after the event's name and time; a row whose alert has no action says only the alert.
// Fixed SIMULATED row, no clock, no pixels. Fails on the old code: the line never showed an action.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {OpenRow} from '../components/trades/TradesList';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const ROW = {id: 'o1', name: 'NIFTY 24500 CE', word: 'hold', stop: 90, target: 120, chips: [], keep: null, file: {time: {}},
  now: {price: 110, word: 'live'}, pnl: 1500, alert: {type: 'TARGET_1_HIT', at: '2026-11-23T10:42:00+05:30', help: 'traded 112', action: 'Book part. Move the stop to 101.00.'}};

describe('T-3972 the last alert says what to do next', () => {
  it('shows the action after the alert', () => {
    const html = render(<OpenRow row={ROW} now={Date.parse('2026-11-23T11:00:00+05:30')} selected={false} onSelect={() => {}} />);
    expect(html).toContain('data-testid="alert-action"');
    expect(text(html)).toMatch(/Last alert .*Book part\. Move the stop to 101\.00\./);
  });
  it('shows only the alert when it has no action', () => {
    const html = render(<OpenRow row={{...ROW, alert: {...ROW.alert, action: null}}} now={Date.parse('2026-11-23T11:00:00+05:30')} selected={false} onSelect={() => {}} />);
    expect(html).toContain('data-testid="alert-line"');
    expect(html).not.toContain('alert-action');
  });
});
