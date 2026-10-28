import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const {entryAlertsView, isEntryAlert} = require('../lib/desk-logic/entry-alert-view.js');

describe('shared option entry-alert view', () => {
  const alert = {decision: 'ALERT_PE', risk: {status: 'ALLOWED'}, decision_id: 'entry-1', created_at: '2026-10-08T06:11:00Z',
    trade_setup: {provider_symbol: 'NIFTY26OCT25200PE', underlying: 'NIFTY', option_type: 'PE', strike: 25200, expiry: '2026-10-28',
      entry_trigger_level: 25210, underlying_invalidation: 25120}};

  it('only includes risk-allowed entry contracts; no trading mode is read (T-2122)', () => {
    expect(isEntryAlert(alert)).toBe(true);
    expect(isEntryAlert({...alert, risk: {status: 'BLOCKED'}})).toBe(false);
    expect(isEntryAlert({...alert, decision: 'CONTEXT'})).toBe(false);
    expect(entryAlertsView({items: [alert]}).rows[0].title).not.toMatch(/SHADOW|PAPER/);
    expect(entryAlertsView({items: [alert, {...alert, decision_id: null}]}).rows).toHaveLength(1);
  });

  it('keeps the reference-only words, selected-contract facts and quick-view identity', () => {
    const view = entryAlertsView({items: [alert]});
    expect(view.status).toBe('1 entry alert · reference charts only; watching is never approval');
    expect(view.rows[0].line).toBe('NIFTY trigger: 25210 | Underlying invalidation: 25120 | PE · strike 25200 · expiry 2026-10-28');
    expect(view.rows[0].contract).toEqual({symbol: 'NIFTY26OCT25200PE', exchange: 'NFO', label: 'NIFTY26OCT25200PE', underlying: 'NIFTY', kind: 'OPTION'});
  });

  it('distinguishes an empty answer from an unavailable read', () => {
    expect(entryAlertsView({items: []}).status).toMatch(/^No entry alert yet today/);
    expect(entryAlertsView(null).status).toMatch(/^Entry alerts unavailable/);
  });
});
