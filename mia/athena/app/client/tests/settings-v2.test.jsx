// T-397 Settings v2 (behind ?settings=v2) and the security fixes that apply to both Settings pages: the request token is
// consumed and stripped from the address bar; no credential UI on the phone; enforcement chips that say whether an
// override is possible; the risk % effect panel (UNAVAILABLE without a margins read, never a default figure); the switch.
// Every figure below is a FIXTURE (SIMULATED), not live data.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { consumeRequestToken, stripKiteParams } from '../app/kite-callback/consume.js';
import { CallbackView } from '../app/kite-callback/CallbackView.jsx';
import SettingsSwitch from '../components/settings-v2/SettingsSwitch.jsx';
import SettingsV2, { SettingsV2View } from '../components/settings-v2/SettingsV2.jsx';
import { KiteConnection, KitePhoneCard, RedirectUrl } from '../components/settings-v2/KiteSection.jsx';
import { RiskChangePanel, RulesRegistry } from '../components/settings-v2/RulesSection.jsx';
import {
  enforcementChip, gateBlock, keyHintText, keyRows, kiteState, parseProposed, probeCause, riskEffect, sessionValidUntil, streakCost,
} from '../components/settings-v2/model.js';
import { SETTINGS_KEY, pickSettingsMode, queryChoice, settingsQuery } from '../components/settings-v2/switch.js';
import { kiteRedirect, runtimeKiteRedirect, validRedirect, isLanRequest } from '../components/settings-v2/server-config.js';

const ROOT = join(__dirname, '..');
const read = (p) => readFileSync(join(ROOT, p), 'utf8');
const TOKEN = 'fixtureReqTok9Q';
const KEY_HINT = 'abcd…';

// ── fixtures (SIMULATED) ───────────────────────────────────────────────────────────────────────────────────────────
const GATE = {
  mode: 'enforce', min_override_chars: 10, equity_entry_cutoff_minutes_before_close: 15,
  checks: { OPTION: ['fo_ban', 'market_session', 'expiry', 'last_entry_time', 'opening_window', 'bid_ask_spread', 'option_volume', 'option_oi', 'quote_vs_levels', 'premium_chase', 'risk_reward'] },
  non_overridable_checks: ['fo_ban', 'quote_vs_levels', 'expiry', 'market_session'],
  non_blocking_checks: ['historical_expectancy', 'risk_reward'],
  ban_exempt_underlyings: ['NIFTY', 'BANKNIFTY'],
};
const row = (id, value, enforcement, extra = {}) => ({ id, value, display: typeof value === 'object' ? JSON.stringify(value) : String(value), enforcement, group: id.split('.')[0], label: id, where: `fixture : ${id}`, ...extra });
const SETTINGS = [
  row('limits.risk_pct', 2, 'ADVISORY'), row('limits.daily_limit_r', 3, 'ADVISORY'),
  row('limits.risk_budget', { max_capital_per_trade_pct: 4 }, 'ADVISORY'),
  row('limits.capital_base', { trading_capital_cap_rupees: 300000, collateral_in_opening_balance: 'UNVERIFIED' }, 'ADVISORY'),
  row('limits.guardrails_enabled', false, 'ADVISORY'), row('limits.no_trade_opening', 15, 'ENFORCED'),
  row('limits.last_entry_time', '14:45', 'ENFORCED'), row('rules.risk_gate_mode', 'enforce', 'ENFORCED'),
  row('rules.risk_gate_details', GATE, 'ENFORCED'), row('rules.min_days_to_expiry_option', 1, 'ENFORCED'),
  row('rules.approval_quote', { max_entry_drift_percent: 10, max_quote_age_seconds: 60 }, 'ENFORCED'),
  row('rules.max_premium_chase_pct', 10, 'ENFORCED', { status: 'UNVALIDATED' }), row('rules.max_spread_pct', 2, 'ENFORCED'),
  row('rules.min_option_volume', 100, 'ENFORCED'), row('rules.min_option_oi', 500, 'ENFORCED'),
  row('rules.min_risk_reward', 1.5, 'ADVISORY'), row('rules.rr_basis', 't2', 'ADVISORY'),
  row('rules.backtest_gate_mode', 'shadow', 'ADVISORY'), row('alerts.quote_stale', 120, 'ADVISORY'),
  row('alerts.early_exit.time_stop', { enabled: true, last_exit_ist: '15:15', minutes_before: 20 }, 'ADVISORY'),
  row('limits.broker_rules', { verified_on: '2026-10-08', mis_square_off_ist: { fo: '15:26' } }, 'ADVISORY'),
  row('rules.trading_mode', 'SHADOW', 'ENFORCED'), row('alerts.forwarding', false, 'ENFORCED'), row('engine.mode', 'observe', 'ENFORCED'),
  row('rules.stock_options', {}, 'NOT_ENFORCED'),
];
const OVERVIEW = { generated_at: '2026-10-08T18:00:00+05:30', settings: SETTINGS };
const TIMES = { preopen: [540, 555], open: 555, cmClose: 915, foCont: [555, 940], indexFrozen: [915, 935] };
const BUDGET_NO_CASH = {
  equity: null, risk_pct: 2, daily_limit_r: 3, max_capital_per_trade_pct: 4, one_r: null,
  capital: { base: null, opening_balance: null, collateral: null, collateral_relation: 'UNVERIFIED', cap_rupees: 300000, cap_binds: false },
  recommended: { risk_pct: { range: [0.5, 1.0], note: 'a 6-loss streak costs 6.2 % at 1 % and 12.1 % at 2 %' } },
  unavailable: { base: 'Kite margins unavailable: Kite session not valid on this machine today' },
};
const BUDGET = {
  ...BUDGET_NO_CASH, equity: 250000, one_r: 5000, unavailable: {},
  capital: { base: 250000, opening_balance: 260000, collateral: 10000, collateral_relation: 'UNVERIFIED', cap_rupees: 300000, cap_binds: false, as_of: '2026-10-08T03:32:00Z' },
};
const STATUS_OK = { connected: true, hasApiKey: true, hasAccessToken: true, tokenExpired: false, apiKeyHint: KEY_HINT };
const STATUS_EXPIRED = { connected: false, hasApiKey: true, hasAccessToken: true, tokenExpired: true, apiKeyHint: KEY_HINT };
const CONFIG = { lan: false, machine: { role: 'live', source: 'MARKETMIND_ROLE (environment)' }, kiteRedirect: { url: 'http://localhost:3000/kite-callback', key: 'MIA_KITE_REDIRECT_URL', source: 'MIA_KITE_REDIRECT_URL (environment)' }, schedule: null, calendar: null };
// 8 Oct 2026 (a Thursday) at given IST times
const ist = (hhmm) => Date.parse(`2026-10-08T${hhmm}:00+05:30`);

function fakeWindow(href) {
  const url = new URL(href);
  const win = {
    location: { pathname: url.pathname, search: url.search, hash: url.hash, href },
    history: { state: null, replaceState: vi.fn((state, _t, next) => {
      const u = new URL(next, 'http://127.0.0.1:3000');
      Object.assign(win.location, { pathname: u.pathname, search: u.search, hash: u.hash, href: u.href });
    }) },
  };
  return win;
}

// ── 1. request token: consumed, stripped from the URL, never in the DOM ─────────────────────────────────────────────
describe('T-397 must-fix 2: the request token never stays in the URL or the page', () => {
  it('reads the token once and strips it (and only the Kite params) from the address bar', () => {
    const win = fakeWindow(`http://127.0.0.1:3000/kite-callback?request_token=${TOKEN}&action=login&status=success&settings=v2`);
    const out = consumeRequestToken(win);
    expect(out).toMatchObject({ token: TOKEN, status: 'success', stripped: true });
    expect(win.history.replaceState).toHaveBeenCalledTimes(1);
    expect(win.location.href).not.toContain(TOKEN);
    expect(win.location.search).toBe('?settings=v2');
    expect(win.location.pathname).toBe('/kite-callback');
  });
  it('handles the hash form and /settings?request_token=', () => {
    const a = fakeWindow(`http://127.0.0.1:3000/kite-callback#request_token=${TOKEN}&status=success`);
    expect(consumeRequestToken(a).token).toBe(TOKEN);
    expect(a.location.href).not.toContain(TOKEN);
    const b = fakeWindow(`http://127.0.0.1:3000/settings?request_token=${TOKEN}`);
    expect(consumeRequestToken(b).token).toBe(TOKEN);
    expect(b.location.href).toBe('http://127.0.0.1:3000/settings');
    const c = fakeWindow('http://127.0.0.1:3000/settings?settings=v2');
    consumeRequestToken(c);
    expect(c.history.replaceState).not.toHaveBeenCalled();
    expect(stripKiteParams(`?request_token=${TOKEN}&x=1`, '?')).toBe('?x=1');
  });
  it('the callback view has no token to render, and offers "Open Kite login again" on failure', () => {
    for (const phase of ['reading', 'connecting', 'success', 'failed', 'none']) {
      const html = renderToStaticMarkup(<CallbackView phase={phase} message="Kite did not accept the login." redirectCount={3} />);
      expect(html).not.toContain(TOKEN);
      expect(html).not.toMatch(/request.?token<|REQUEST TOKEN|Copy/i);
      if (phase === 'failed') {
        expect(html).toContain('Open Kite login again');
        expect(html).toContain('href="/api/broker/kite/login"');
      }
    }
  });
  it('no paste fallback and no token display remain in either page (source guard)', () => {
    const callback = read('app/kite-callback/page.jsx') + read('app/kite-callback/CallbackView.jsx');
    expect(callback).not.toMatch(/clipboard|setToken|\{token\}|Paste it into Settings/);
    expect(callback).toMatch(/consumeRequestToken\(window\)/);
    expect(read('app/kite-callback/layout.jsx')).toMatch(/referrer: 'no-referrer'/);
    const legacy = read('components/settings/LegacySettingsPage.jsx');
    expect(legacy).not.toMatch(/kite-request-token|Paste request_token|paste and click promptly/);
    expect(legacy).toMatch(/consumeRequestToken\(window\)\.token/);
    expect(legacy).not.toMatch(/http:\/\/localhost:3000\/kite-callback/);   // redirect URL comes from configuration
  });
});

// ── 2. enforcement chips ────────────────────────────────────────────────────────────────────────────────────────────
describe('T-397 must-fix 6: chips say whether an override is possible', () => {
  const gate = gateBlock(SETTINGS);
  const chip = (id) => enforcementChip(SETTINGS.find(r => r.id === id), gate);
  it('never overridable vs override with a written reason, read from risk.yaml idea_gate', () => {
    expect(chip('rules.min_days_to_expiry_option')).toMatchObject({ code: 'NEVER', label: 'ENFORCED · never overridable' });
    expect(chip('rules.approval_quote').code).toBe('NEVER');
    expect(chip('rules.max_premium_chase_pct')).toMatchObject({ code: 'OVERRIDE', label: 'ENFORCED · override with written reason (10+ characters)' });
    expect(chip('rules.max_spread_pct').code).toBe('OVERRIDE');
    expect(chip('limits.no_trade_opening').code).toBe('OVERRIDE');
  });
  it('advisory, advisory off, not blocking, not enforced, broker fact, environment only, fail closed', () => {
    expect(chip('limits.risk_pct')).toMatchObject({ code: 'ADVISORY', label: 'ADVISORY' });
    expect(chip('limits.guardrails_enabled')).toMatchObject({ code: 'ADVISORY_OFF', label: 'ADVISORY · OFF' });
    expect(chip('rules.min_risk_reward').code).toBe('NOT_BLOCKING');
    expect(chip('rules.stock_options')).toMatchObject({ code: 'NOT_ENFORCED', label: 'NOT ENFORCED' });
    expect(chip('limits.broker_rules').label).toBe('BROKER FACT');
    expect(chip('rules.trading_mode').label).toBe('ENFORCED · environment only');
    expect(chip('rules.risk_gate_mode').label).toBe('ENFORCED · fail closed');
    expect(enforcementChip({ id: 'x.y' }, gate).code).toBe('UNKNOWN');
  });
  it('the override rule is never assumed when risk.yaml idea_gate is unreadable', () => {
    expect(enforcementChip(SETTINGS.find(r => r.id === 'rules.max_spread_pct'), null).label).toMatch(/override rule UNAVAILABLE/);
  });
  it('the key rows include the gates the review found missing, with values from the data', () => {
    const rows = keyRows(SETTINGS, { times: TIMES, eraId: 'NSE-CAS-2026-08' });
    const by = Object.fromEntries(rows.map(r => [r.key, r]));
    expect(by.fo_ban.chip.code).toBe('NEVER');
    expect(by.fo_ban.value).toContain('NIFTY, BANKNIFTY');
    expect(by.market_session).toMatchObject({ value: 'F&O 09:15-15:40' });
    expect(by.market_session.chip.code).toBe('NEVER');
    expect(by['rules.min_days_to_expiry_option'].value).toBe('1 day minimum');
    expect(by['rules.min_option_volume'].value).toBe('100 contracts');
    expect(by['rules.min_option_oi'].value).toBe('500 contracts');
    expect(by['rules.risk_gate_mode'].value).toBe('enforce');
    expect(by.equity_cutoff.value).toMatch(/^15:00 \(15 min before the 15:15 cash close\)/);
    expect(by.equity_cutoff.chip.code).toBe('OVERRIDE');
    expect(by['limits.guardrails_enabled'].chip.label).toBe('ADVISORY · OFF');
    expect(by['alerts.early_exit.time_stop'].value).toBe('15:15');
    expect(by.mis_fo).toMatchObject({ value: '15:26' });
    expect(by.mis_fo.chip.label).toBe('BROKER FACT');
    expect(by.trading_capital_cap_rupees.value).toBe('₹3,00,000');
    expect(by['limits.daily_limit_r'].meaning).toContain('loss if every stop fills, from entry, charges included');
    expect(by['alerts.quote_stale'].meaning).toContain('A pause is itself a risk');
  });
  it('a missing registry row reads UNAVAILABLE; the count comes from the data', () => {
    const rows = keyRows([], { times: null });
    expect(rows.find(r => r.key === 'rules.min_option_oi').value).toMatch(/^UNAVAILABLE/);
    expect(rows.find(r => r.key === 'market_session').value).toMatch(/UNAVAILABLE/);
    const html = renderToStaticMarkup(<RulesRegistry overview={OVERVIEW} rows={keyRows(SETTINGS, { times: TIMES })} learn={false} />);
    expect(html).toContain(`data-testid="rules-count">${keyRows(SETTINGS, { times: TIMES }).length}<`);
    expect(html).toContain(`${SETTINGS.length} registry settings in all`);
    expect(html).toContain('data-chip="NEVER"');
    expect(html).toContain('data-chip="OVERRIDE"');
  });
});

// ── 3. risk % change panel ──────────────────────────────────────────────────────────────────────────────────────────
describe('T-397 must-fix 5: the risk change shows its effect in money, UNAVAILABLE without cash', () => {
  it('no margins read: every money figure is UNAVAILABLE with the reason, never the ₹3,00,000 cap', () => {
    const eff = riskEffect(BUDGET_NO_CASH, 1);
    expect(eff.available).toBe(false);
    for (const r of eff.rows.slice(0, 3)) {
      expect(r.now).toMatch(/^UNAVAILABLE \(Kite margins unavailable/);
      expect(r.next).toMatch(/^UNAVAILABLE/);
    }
    const html = renderToStaticMarkup(<RiskChangePanel budget={BUDGET_NO_CASH} learn={false} initialProposed="1" />);
    expect(html).toContain('NO MARGINS READ');
    expect(html).not.toMatch(/₹3,00,000\.?0*<\/td>|₹6,000|₹3,000/);
    expect(html).toContain('Takes effect next session via the 15:45-20:00 release window');
    expect(html).toContain('Lots are recalculated; the stop never moves (R-083).');
    expect(html).toMatch(/How it is changed: there is no write control here/);
    expect(html).not.toMatch(/<button[^>]*>(Save|Apply)/);
  });
  it('the risk budget unreadable is UNAVAILABLE too', () => {
    const eff = riskEffect(null, 1);
    expect(eff.rows[0].now).toBe('UNAVAILABLE (risk budget unreadable (/api/orchestrator/risk-budget))');
  });
  it('with a base: 1R, daily budget and capital cap now and proposed; the streak arithmetic of T-400 example 7', () => {
    const eff = riskEffect(BUDGET, 1);
    expect(eff.rows[0]).toMatchObject({ now: '₹5,000', next: '₹2,500' });
    expect(eff.rows[1]).toMatchObject({ now: '₹15,000', next: '₹7,500' });
    expect(eff.rows[2]).toMatchObject({ now: '₹10,000', next: '₹10,000' });
    expect(streakCost(1)).toEqual({ lossPct: 6.2, recoveryPct: 6.6 });
    expect(streakCost(2)).toEqual({ lossPct: 12.1, recoveryPct: 13.7 });
    expect(eff.rows[3].now).toContain('−12.1 %');
    expect(eff.rows[3].next).toContain('−6.2 %');
  });
  it('a proposed value is never clamped; nonsense is refused', () => {
    expect(parseProposed('3.5')).toBe(3.5);
    expect(riskEffect(BUDGET, 3.5).outside).toBe(true);
    for (const bad of ['', '0', '-1', 'abc', '100']) expect(parseProposed(bad)).toBeNull();
  });
});

// ── 4. Kite state, key hint, probes, redirect URL ───────────────────────────────────────────────────────────────────
describe('T-397 must-fix 3 and 4: Kite expiry, mid-day loss, redirect URL from configuration', () => {
  const phase = (id) => ({ id, times: TIMES });
  it('connected: valid until 06:00 tomorrow (Kite docs)', () => {
    const s = kiteState({ status: STATUS_OK, phase: phase('SESSION'), machineRole: 'live', now: ist('10:00') });
    expect(s.code).toBe('CONNECTED');
    expect(s.line).toContain('valid until 06:00 tomorrow (Kite Connect docs, read 8 Oct 2026)');
    expect(sessionValidUntil(ist('05:00'))).toBe('06:00 today');
  });
  it('a session that dies mid-day says "log in again now" and that the 1R stays frozen', () => {
    const s = kiteState({ status: STATUS_EXPIRED, phase: phase('SESSION'), machineRole: 'live', now: ist('11:02'), frozenAt: '09:02' });
    expect(s.code).toBe('ENDED_IN_SESSION');
    expect(s.banner).toBe("Kite session ended (noticed 11:02) · quotes, fills and positions stopped · today's 1R stays frozen from 09:02 · log in again now (step 2, live PC).");
    expect(s.login).toBe('Log in again now');
    expect(s.banner).not.toMatch(/tomorrow/);
  });
  it('06:00 to the pre-open: log in before 09:00 (from the schedule)', () => {
    const s = kiteState({ status: STATUS_EXPIRED, phase: phase('EARLY'), machineRole: 'live', now: ist('07:30') });
    expect(s.banner).toBe("Log in before 09:00 so today's start-of-day cash can be read.");
  });
  it('dev PC hides step 2; unreadable status is not "disconnected"', () => {
    expect(kiteState({ status: STATUS_OK, machineRole: 'dev' })).toMatchObject({ code: 'DEV_PC', step2: false });
    expect(kiteState({ status: null, statusError: 'HTTP 503' }).line).toMatch(/not the same as disconnected/);
  });
  it('key hint has one labelled form; probe failures name a likely cause', () => {
    expect(keyHintText(KEY_HINT)).toBe('abcd···· (first 4 characters shown)');
    expect(keyHintText('')).toBe('none saved');
    expect(probeCause({ name: 'historical', ok: false, httpStatus: 403, message: 'Insufficient permission for that call.' })).toMatch(/plan contents UNVERIFIED/);
    expect(probeCause({ name: 'profile', ok: false, httpStatus: 403, message: 'Incorrect `api_key` or `access_token`.' })).toMatch(/log in again/);
  });
  it('the redirect URL is read from configuration (env first, then mia.conf); not set is NOT CONFIGURED', () => {
    expect(kiteRedirect({ env: { MIA_KITE_REDIRECT_URL: 'http://localhost:3000/kite-callback' } })).toMatchObject({ url: 'http://localhost:3000/kite-callback', source: 'MIA_KITE_REDIRECT_URL (environment)' });
    expect(kiteRedirect({ env: {}, miaConf: 'MIA_ROLE=live\nMIA_KITE_REDIRECT_URL="http://127.0.0.1:3000/kite-callback"\n' }).url).toBe('http://127.0.0.1:3000/kite-callback');
    expect(kiteRedirect({ env: {}, miaConf: '' })).toMatchObject({ url: null, source: 'not set' });
    expect(kiteRedirect({ env: { MIA_KITE_REDIRECT_URL: 'javascript:alert(1)' } }).url).toBeNull();
    expect(validRedirect('http://localhost:3000/settings')).toBeNull();
    expect(validRedirect('http://u:p@localhost:3000/kite-callback')).toBeNull();
    const html = renderToStaticMarkup(<RedirectUrl redirect={{ url: null, key: 'MIA_KITE_REDIRECT_URL', source: 'not set' }} />);
    expect(html).toContain('NOT CONFIGURED');
    expect(html).not.toContain('localhost:3000');
    expect(renderToStaticMarkup(<RedirectUrl redirect={CONFIG.kiteRedirect} />)).toContain('>Copy<');
    expect(isLanRequest(new Headers({ 'x-mia-lan-gateway': '1' }))).toBe(true);
    expect(isLanRequest(new Headers())).toBe(false);
  });
  it('uses the callback value explicitly passed from the live server process', () => {
    expect(runtimeKiteRedirect({ redirectUrl: 'http://localhost:3000/kite-callback' }))
      .toMatchObject({ url: 'http://localhost:3000/kite-callback', source: 'MIA_KITE_REDIRECT_URL (environment)' });
    expect(read('components/settings-v2/server-config.js')).toMatch(/redirectUrl = process\.env\.MIA_KITE_REDIRECT_URL/);
  });
});

// ── 5. phone: read-only with no credential UI at all ────────────────────────────────────────────────────────────────
describe('T-397: the phone gets no credential UI', () => {
  const credentialUi = /<input|<form|type="password"|API secret|API key|>Disconnect<|Run checks|Save key|abcd|kite\/login/i;
  it('the phone view shows the state and the registry, and no field, key hint, user ID or cash', () => {
    const html = renderToStaticMarkup(<SettingsV2View config={{ ...CONFIG, lan: true }} viewer="phone" now={ist('10:00')}
      kite={{ data: STATUS_OK, error: '' }} budget={{ data: BUDGET, error: '' }} overview={{ data: OVERVIEW, error: '' }} />);
    expect(html).toContain('data-viewer="phone"');
    expect(html).toContain('Read-only (remote)');
    expect(html).toContain('CONNECTED');
    expect(html).toContain('No user ID, cash or key hint over the Wi-Fi.');
    expect(html).not.toMatch(credentialUi);
    expect(html).not.toMatch(/₹2,50,000|₹2,60,000|250000|260000/);
  });
  it('Tailscale is classified as a trusted app host by the shared transport policy', () => {
    expect(read('lib/backend-transport.js')).toContain('export const isTrustedAppHostname');
    expect(read('components/settings-v2/SettingsV2.jsx')).toContain('isTrustedAppHostname(window.location.hostname)');
    expect(read('components/session-v2/SessionV2.jsx')).toContain('isTrustedAppHostname(window.location.hostname)');
    expect(read('components/personal-v2/PersonalTradesV2.jsx')).toContain('isTrustedAppHostname(window.location.hostname)');
    expect(read('components/SessionControl.jsx')).toContain('isTrustedAppHostname(window.location.hostname)');
  });
  it('the current Settings page does not treat a remote browser as the legacy LAN gateway', () => {
    const Legacy = ({ lanReadOnly }) => <div data-legacy={String(lanReadOnly)}>current settings</div>;
    const html = renderToStaticMarkup(<SettingsSwitch config={CONFIG} Legacy={Legacy} initialMode="v1" initialRemote={false} />);
    expect(html).toContain('data-legacy="false"');
  });
  it('until the viewer is known (first render) Settings v2 uses the restricted placeholder', () => {
    const html = renderToStaticMarkup(<SettingsV2 config={CONFIG} />);
    expect(html).toContain('data-viewer="phone"');
    expect(html).not.toMatch(credentialUi);
  });
  it('the phone Kite card never carries the key hint', () => {
    const s = kiteState({ status: STATUS_OK, phase: { id: 'SESSION', times: TIMES }, now: ist('10:00') });
    expect(renderToStaticMarkup(<KitePhoneCard state={s} />)).not.toMatch(/abcd|login time/);
  });
  it('the PC view has the three steps, a password field and the configured redirect URL; dev PC hides step 2', () => {
    const html = renderToStaticMarkup(<SettingsV2View config={CONFIG} viewer="pc" section="kite" now={ist('10:00')}
      kite={{ data: STATUS_OK, error: '' }} budget={{ data: BUDGET, error: '' }} overview={{ data: OVERVIEW, error: '' }} />);
    expect(html).toContain('type="password"');
    expect(html).toContain('http://localhost:3000/kite-callback');
    expect(html).toContain('abcd···· (first 4 characters shown)');
    expect(html).toContain('Saving a new key and secret ends the current session.');
    expect(html).toContain('Ends the API session and keeps the key and secret; prices and fills stop until step 2.');
    expect(html).toContain('href="/api/broker/kite/login"');
    expect(html).not.toMatch(/request_token|Paste/);
    const s = kiteState({ status: STATUS_OK, machineRole: 'dev' });
    const dev = renderToStaticMarkup(<KiteConnection state={s} status={STATUS_OK} redirect={CONFIG.kiteRedirect} cashLine="x" learn={false} />);
    expect(dev).not.toContain('href="/api/broker/kite/login"');
    expect(dev).toContain('Never log in here');
  });
  it('the current page hides its credential, account and import sections over the LAN (source guard)', () => {
    const legacy = read('components/settings/LegacySettingsPage.jsx');
    expect(legacy.match(/\{!lanReadOnly && \(<section/g)).toHaveLength(3);
    expect(legacy).toContain('Remote device restrictions');
    expect(legacy).toContain('Read-only through the legacy home Wi-Fi gateway.');
  });
});

// ── 6. the switch ───────────────────────────────────────────────────────────────────────────────────────────────────
describe('T-397: ?settings=v2 or the remembered toggle; v2 is the default since D-30 (9 Oct)', () => {
  const store = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), m }; };
  it('picks and remembers', () => {
    const s = store();
    expect(pickSettingsMode(null, s)).toBe('v2');
    expect(pickSettingsMode('v2', s)).toBe('v2');
    expect(s.m.get(SETTINGS_KEY)).toBe('v2');
    expect(pickSettingsMode(null, s)).toBe('v2');
    expect(pickSettingsMode('v1', s)).toBe('v1');
    expect(pickSettingsMode(null, s)).toBe('v1');
    expect(queryChoice(['v2'])).toBe('v2');
    expect(queryChoice('v3')).toBeNull();
    expect(settingsQuery('?settings=v2&x=1')).toBe('v2');
    const broken = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); } };
    expect(pickSettingsMode(null, broken)).toBe('v2');
    expect(pickSettingsMode('v1', broken)).toBe('v1');
    expect(pickSettingsMode('v2', broken)).toBe('v2');
  });
  it('renders nothing until the choice is known, then the current page or v2', () => {
    const Legacy = ({ lanReadOnly }) => <div data-legacy={String(lanReadOnly)}>current settings</div>;
    expect(renderToStaticMarkup(<SettingsSwitch config={CONFIG} Legacy={Legacy} />)).toBe('');
    const v1 = renderToStaticMarkup(<SettingsSwitch config={CONFIG} Legacy={Legacy} initialMode="v1" initialRemote={false} />);
    expect(v1).toContain('data-legacy="false"');
    expect(v1).toContain('href="?settings=v2"');
    const lan = renderToStaticMarkup(<SettingsSwitch config={{ ...CONFIG, lan: true }} Legacy={Legacy} initialMode="v1" initialRemote={false} />);
    expect(lan).toContain('data-legacy="true"');
    const remote = renderToStaticMarkup(<SettingsSwitch config={CONFIG} Legacy={Legacy} initialMode="v1" initialRemote />);
    expect(remote).toContain('data-legacy="true"');
    const v2 = renderToStaticMarkup(<SettingsSwitch config={CONFIG} Legacy={Legacy} initialMode="v2" />);
    expect(v2).toContain('data-viewer=');
    expect(v2).not.toContain('current settings');
  });
  it('the settings page wires the switch and the server-read configuration', () => {
    expect(read('app/settings/page.jsx')).toMatch(/<SettingsSwitch config=\{config\} Legacy=\{LegacySettingsPage\} \/>/);
    expect(read('app/settings/layout.jsx')).toMatch(/loadSettingsConfig\(\{headers: headers\(\)\}\)/);
  });
});
