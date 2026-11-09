import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {FamilyRules} from '../components/backtesting/FamilyRules.jsx';
import {registerView} from '../lib/strategy-register.js';
import StatusChip from '../components/ui/StatusChip';
const registerCards = ({data, owner = false}) => registerView(data).rows.map(r => ({id: `register-${r.id}`, title: r.label,
  chip: <StatusChip {...r.chip} />, body: <FamilyRules row={r} owner={owner} />}));   // T-3273: the register block of a family's detail

// T-3075: a paper trial proven on paper reads as the owner's review on its card (act-now next step), its stage reads
// "on paper", never a code. SIMULATED fixture, behaviour only. Fails on the old code: no PAPER stage or
// PROVEN_ON_PAPER chip, so the card read "Not available" with the raw stage code.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const step = 'Your review: read its paper and backtest evidence and decide whether it may go live';
const TRIAL = {family: 'TRIAL_NIFTY_ORB60', label: 'NIFTY 60-minute opening range break', kind: 'PAPER_TRIAL', stage: 'PAPER',
  stage_reason: 'a pre-registered forward paper trial', live: {state: 'INSUFFICIENT', cells: []}, shadow: {observed: 0},
  trend: {state: 'INSUFFICIENT'}, evidence: {}, changelog: [], rule_version: {label: 't2960_nifty_orb60_forward_trial_preregistration', hash: '46a4b3656edd'},
  backtest: {state: 'OK', sides: [{side: 'CE', basis: 'LONG_RUN', trades: 140, expectancy_rs: 60, certification: 'NOT_CERTIFIED'}]},
  test_status: {state: 'PROVEN_ON_PAPER', short: 'Proven on paper: your review', why: 'Proven: 30 paper ideas', next: step,
    next_short: 'Your review', owner: step}};

describe('a paper trial proven on paper', () => {
  it('its card says proven on paper and the next step is the owner review', () => {
    const view = registerView({families: [TRIAL]});
    expect(view.rows[0].chip).toEqual({state: 'SHADOW', label: 'PROVEN ON PAPER: YOUR REVIEW'});
    expect(view.rows[0].status.owner).toBe(step);
    expect(view.rows[0].stageWords).toContain('never Ready to take');
    const face = text(renderToStaticMarkup(<>{registerCards({data: {families: [TRIAL]}, error: ''}).map(c => <section key={c.id}>{c.chip}{c.body}</section>)}</>));
    expect(face).toContain('PROVEN ON PAPER: YOUR REVIEW');
    expect(face).toContain('Your review');
    expect(face).not.toContain('PAPER_TRIAL');
  });

  it('still testing, the stage chip says on paper', () => {
    const testing = {...TRIAL, test_status: null};
    expect(registerView({families: [testing]}).rows[0].chip).toEqual({state: 'RESEARCH', label: 'ON PAPER'});
  });
});
