import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {GoLive, pressGoLive} from '../components/backtesting/FamilyRules.jsx';
import {FamilyRules} from '../components/backtesting/FamilyRules.jsx';
import {backtestView, goLivePath, goLiveView, NOT_CERTIFIED_REASON} from '../lib/strategy-register.js';
import {REGISTER} from './e2e/support/strategy-register-fixture';
import {registerView} from '../lib/strategy-register.js';
import StatusChip from '../components/ui/StatusChip';
const registerCards = ({data, owner = false}) => registerView(data).rows.map(r => ({id: `register-${r.id}`, title: r.label,
  chip: <StatusChip {...r.chip} />, body: <FamilyRules row={r} owner={owner} />}));   // T-3273: the register block of a family's detail

// T-2873 (owner 6 Nov 2026): an owner-only go-live button per backtest side on Research › My strategies (Rules and
// strategies). Before, the card had no button: owner_go_live was not shown and approval was only the command line.
// Off by default, disabled with the plain reason until the side is certified, a confirm step, the state after.
// SIMULATED register fixture; the POST is a mock (no network).
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const RegisterBody = props => <>{registerCards(props).map(c => <section key={c.id}>{c.body}</section>)}</>;
const OFF = {switch: 'OFF', certified: true, owner_hold: null};

describe('go-live button model', () => {
  it('is off and disabled with the reason when the side is not certified (also with no switch at all)', () => {
    for (const v of [goLiveView('STAGED_BREAKOUT', 'CE', {switch: 'OFF', certified: false}, 'REJECTED'),
      goLiveView('STAGED_BREAKOUT', 'CE', undefined, 'NOT_CERTIFIED')]) {
      expect(v).toMatchObject({on: false, canPress: false, state: 'Off', action: null, reason: NOT_CERTIFIED_REASON});
    }
    expect(NOT_CERTIFIED_REASON).toBe('Not certified yet: needs a passing backtest certificate');
  });

  it('a certified side offers Go live (APPROVE); an ON side offers Withdraw; each with a confirm', () => {
    const off = goLiveView('STAGED_BREAKOUT', 'CE', OFF, 'CERTIFIED');
    expect(off).toMatchObject({on: false, canPress: true, label: 'Go live', action: 'APPROVE', state: 'Off'});
    expect(off.confirm).toMatch(/^Go live for staged breakout CE\?.*Never an order\.$/);
    const on = goLiveView('STAGED_BREAKOUT', 'CE', {...OFF, switch: 'ON'}, 'CERTIFIED');
    expect(on).toMatchObject({on: true, canPress: true, label: 'Withdraw go-live', action: 'WITHDRAW', state: 'On: approved by you'});
    expect(goLiveView('X', 'PE', {...OFF, owner_hold: 'WITHDRAWN'}, 'CERTIFIED').state).toBe('Off (withdrawn by you)');
    expect(goLiveView('X', 'PE', {...OFF, owner_hold: 'ROLLED_BACK'}, 'CERTIFIED').canPress).toBe(false);
  });

  it('each backtest side of a family carries its button view', () => {
    const bt = backtestView({state: 'OK', sides: [{side: 'CE', certification: 'CERTIFIED', owner_go_live: OFF}]}, 'STAGED_BREAKOUT');
    expect(bt.sides[0].goLive).toMatchObject({action: 'APPROVE', canPress: true});
    expect(goLivePath('STAGED_BREAKOUT', 'CE')).toBe('/api/ideas/backtest/go-live/STAGED_BREAKOUT/CE');
  });
});

describe('go-live button on the family card', () => {
  const view = goLiveView('STAGED_BREAKOUT', 'CE', OFF, 'CERTIFIED');

  it('the owner sees the button; a viewer sees only the state; uncertified is disabled with the reason', () => {
    const owner = text(renderToStaticMarkup(<GoLive family="STAGED_BREAKOUT" side="CE" view={view} owner />));
    expect(owner).toContain('CE go-live: Off');
    expect(owner).toContain('Go live');
    const viewer = renderToStaticMarkup(<GoLive family="STAGED_BREAKOUT" side="CE" view={view} owner={false} />);
    expect(viewer).not.toContain('<button');
    const blocked = renderToStaticMarkup(<GoLive family="F" side="CE" view={goLiveView('F', 'CE', undefined, 'NOT_CERTIFIED')} owner />);
    expect(blocked).toMatch(/<button[^>]*disabled/);
    expect(text(blocked)).toContain('Not certified yet');                  // the face, in a few words (T-2532)
    expect(blocked).toContain(`title="${NOT_CERTIFIED_REASON}"`);           // the full reason, one hover away
  });

  it('the confirm step names what changes and offers Yes / Cancel', () => {
    const html = text(renderToStaticMarkup(<GoLive family="STAGED_BREAKOUT" side="CE" view={view} owner initialAsking />));
    expect(html).toContain('Go live for staged breakout CE?');
    expect(html).toContain('Yes, go live');
    expect(html).toContain('Cancel');
  });

  it('a confirmed press posts the action with confirm and says the state after; a refusal says why', async () => {
    const post = vi.fn(async () => ({owner_go_live: {switch: 'ON'}}));
    expect(await pressGoLive('STAGED_BREAKOUT', 'CE', view, post)).toBe('Go-live is now on.');
    expect(post).toHaveBeenCalledWith('/api/ideas/backtest/go-live/STAGED_BREAKOUT/CE', {action: 'APPROVE', confirm: true});
    const refused = vi.fn(async () => { throw new Error(`Not done: ${NOT_CERTIFIED_REASON}`); });
    expect(await pressGoLive('STAGED_BREAKOUT', 'CE', view, refused)).toBe(`Not done: ${NOT_CERTIFIED_REASON}`);
    const never = vi.fn();
    await pressGoLive('F', 'CE', goLiveView('F', 'CE', undefined, 'NOT_CERTIFIED'), never);
    expect(never).not.toHaveBeenCalled();
  });

  it('the register card renders a go-live line per backtest side, buttons only for the owner', () => {
    const viewer = renderToStaticMarkup(<RegisterBody data={REGISTER} error="" />);
    const owner = renderToStaticMarkup(<RegisterBody data={REGISTER} error="" owner />);
    const sides = REGISTER.families.reduce((n, f) => n + ((f.backtest?.state && ['OK', 'OLDER_VERSION', 'NONE', 'EMPTY'].includes(f.backtest.state)) ? (f.backtest.sides || []).length : 0), 0);
    expect((viewer.match(/data-testid="go-live"/g) || []).length).toBe(sides);
    expect(viewer).not.toContain('data-testid="go-live-button"');
    expect((owner.match(/data-testid="go-live-button"/g) || []).length).toBe(sides);
  });
});
