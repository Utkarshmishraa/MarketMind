// Owner 5 Nov 11:05 (gap day): the NIFTY plan card said "Bullish above not set (bullish above not in today's plan)" while
// the service served why: band CROSSED with its text. The face now says the served reason instead of two bare "not set".
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import NiftyPlanCard, {niftyPlanView, PlanHistory} from '../components/dashboard/NiftyPlanCard.jsx';
import {niftyPlanTiles} from '../components/dashboard/drawerTiles.js';

const TEXT = 'Plan not clear today: NIFTY opened above the previous-day high 23,961, so the opening-range low 24,306 is above it and the bullish and bearish levels cross; no bias from this plan.';
const plan = band => ({today: {session: '2026-11-05', set_at_ist: '09:30', status: 'PENDING', band, text: TEXT,
  levels: {bullish_above: null, bearish_below: null, upside: [], downside: [], previous_close: 23960.6}}});

describe('NIFTY plan card on a crossed (gap) day', () => {
  it('says the served reason, not two bare "not set" lines', () => {
    const html = renderToStaticMarkup(<NiftyPlanCard view={niftyPlanView(plan('CROSSED'), 24400)} />);
    expect(html).toContain('Plan not clear today: NIFTY opened above the previous-day high 23,961');
    expect(html).not.toContain('not set (');
    expect(html).toContain('Gap day: no tested plan');   // T-2966: old code left the bias empty with no word
  });
  // T-2881: the card's drawer (Bullish above / Bearish below tiles) gives the same served reason, not "not in today's plan"
  it('the drawer level tiles give the served reason', () => {
    const tiles = niftyPlanTiles(niftyPlanView(plan('CROSSED'), 24400), Date.parse('2026-11-05T11:05:00+05:30'));
    for (const key of ['above', 'below']) {
      const foot = tiles.find(t => t.key === key).foot;
      expect(foot).toContain('opened above the previous-day high 23,961');
      expect(foot).not.toContain('not in today');
    }
  });
  it('a plan with no levels for another reason keeps the old lines', () => {
    const html = renderToStaticMarkup(<NiftyPlanCard view={niftyPlanView(plan('NONE'), 24400)} />);
    expect(html).toContain('not set (bullish above not in today');
  });
});

// T-3030 (owner 6 Nov): the drawer's "Last sessions" listed the gap days 2, 3 and 5 Nov as "above Not available ·
// below Not available"; a past plan without levels now says the served reason.
describe('NIFTY plan history on a crossed (gap) day', () => {
  const hist = extra => ({today: null, history: [{session: '2026-11-05', set_at_ist: '09:30', status: 'LAPSED',
    window_closes_ist: '15:40', levels: {bullish_above: null, bearish_below: null}, ...extra},
  {session: '2026-11-04', set_at_ist: '09:30', status: 'LAPSED', window_closes_ist: '15:40', band: 'CLEAR',
    levels: {bullish_above: 23810.85, bearish_below: 23700.8}, levels_reason: null}]});
  it('says the served levels_reason, never "Not available"', () => {
    const html = renderToStaticMarkup(<PlanHistory history={niftyPlanView(hist({band: 'CROSSED', text: TEXT, levels_reason: TEXT})).history} />);
    expect(html).toContain('opened above the previous-day high 23,961');
    expect(html).not.toContain('Not available');
    expect(html).toContain('above 23,810.85 · below 23,700.8');
  });
  it('an older row without levels_reason still gives the crossed text, else a plain reason', () => {
    expect(niftyPlanView(hist({band: 'CROSSED', text: TEXT})).history[0].reason).toContain('opened above the previous-day high');
    const html = renderToStaticMarkup(<PlanHistory history={niftyPlanView(hist({})).history} />);
    expect(html).toContain('no levels stored with this plan');
    expect(html).not.toContain('Not available');
  });
});
