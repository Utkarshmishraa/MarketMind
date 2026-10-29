// T-1944 / T-1218 (lead decision 26 Oct: ONE pre-market home = the Dashboard Morning brief). Live 29 Oct: the brief and
// the NIFTY plan card both showed "Bias · Trend up · Orchestrator regime snapshot · as of 28 Oct 15:14 IST". Old code: the
// plan card always drew the same Bias block. SIMULATED fixture, fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import MorningBrief from '../components/dashboard/MorningBrief.jsx';
import NiftyPlanCard from '../components/dashboard/NiftyPlanCard.jsx';

const AT = '2026-10-28T09:44:37+00:00';
const bias = {value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: AT, stale: false};
const plan = {morning_brief: {bias, levels: null, events: {items: []}, fno_ban: {items: []}, yesterday: {}}};
const sessionPlan = {bias, today: null, history: [], reason: 'no NIFTY plan recorded today yet'};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'");
const count = (s, w) => s.split(w).length - 1;

describe('T-1944 one pre-market home', () => {
  it('before the open the bias is in the Morning brief only; the plan card links to it', () => {
    const brief = text(renderToStaticMarkup(<MorningBrief plan={plan} leaders={[]} laggards={[]} movers={{rising: [], falling: []}} />));
    const card = text(renderToStaticMarkup(<NiftyPlanCard sessionPlan={sessionPlan} briefShown />));
    expect(count(`${brief} ${card}`, 'Trend up')).toBe(1);
    expect(card).not.toMatch(/Bias|market trend check/);
    expect(card).toContain("Market bias and the day's overview:");
    expect(`${brief} ${card}`).not.toMatch(/Orchestrator/);
  });
  it('in the session (no brief) the plan card keeps the bias, in words', () => {
    const card = text(renderToStaticMarkup(<NiftyPlanCard sessionPlan={sessionPlan} />));
    expect(count(card, 'Trend up')).toBe(1);
    expect(card).toContain("MIA's market trend check");
    expect(card).not.toMatch(/Orchestrator/);
  });
});
