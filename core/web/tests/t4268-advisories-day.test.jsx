// @vitest-environment node
// T-4268 (live review 20 Nov 2026, 04:06): the card 'Today's advisories - Act now' showed Thursday's 're-entered NIFTY 4 min after a
// losing exit'. Advisory lines the trades service says are about an earlier session are filed under that day, not as an act-now
// card for today. Fails on the old code: no advisoryPastDay, every line amber. Fixed SIMULATED notes; behaviour, not layout.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {DayNotes, advisoryPastDay} from '../components/trades/ListExtras.jsx';

const LINE = 'Advisory: on Thu 19 Nov you re-entered NIFTY 4 min after a losing exit (exit 15:02, re-entry 15:06).';
const NOW = Date.parse('2026-11-20T04:06:00+05:30');

describe('T-4268 advisories belong to the day they apply to', () => {
  it('a block that names an earlier day is that day, not today', () => {
    expect(advisoryPastDay({state: 'ok', advisories: [LINE], advisories_for: 'Thu 19 Nov'})).toBe('Thu 19 Nov');
    expect(advisoryPastDay({state: 'ok', advisories: [LINE], advisories_for: null})).toBeNull();
    expect(advisoryPastDay({state: 'ok', advisories: [], advisories_for: 'Thu 19 Nov'})).toBeNull();   // no lines: nothing to file
    expect(advisoryPastDay({state: 'ok', accounts: [{advisories: [LINE], advisories_for: 'Thu 19 Nov'}, {advisories: [LINE], advisories_for: null}]})).toBeNull();
    expect(advisoryPastDay(null)).toBeNull();
  });

  it("an earlier day's line is not drawn in the act-now tone", () => {
    const past = renderToStaticMarkup(<DayNotes notes={{state: 'ok', advisories: [LINE], advisories_for: 'Thu 19 Nov'}} now={NOW} />);
    expect(past).toContain('data-tone="info"');
    expect(past).not.toContain('data-tone="act"');
    const today = renderToStaticMarkup(<DayNotes notes={{state: 'ok', advisories: [LINE], advisories_for: null}} now={NOW} />);
    expect(today).toContain('data-tone="act"');
  });
});
