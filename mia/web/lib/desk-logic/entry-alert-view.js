"use strict";

// The one read-only view for entry alerts, shared by Desk Review and Charts.
const isEntryAlert = e => Boolean(e && ['ALERT_CE', 'ALERT_PE'].includes(e.decision) && ['PAPER', 'ALERT'].includes(e.mode)
  && e.risk && e.risk.status === 'ALLOWED' && e.trade_setup && e.decision_id);

function entryAlertsView(body) {
  const items = body && Array.isArray(body.items) ? body.items.filter(isEntryAlert) : null;
  if (!items) return {status: 'Entry alerts unavailable (GET /history/latest did not answer).', rows: []};
  if (!items.length) return {status: 'No entry alert yet today. Each triggered contract opens its chart here (reference only).', rows: []};
  return {status: `${items.length} entry alert${items.length === 1 ? '' : 's'} · reference charts only; watching is never approval`, rows: items.map(a => {
    const c = a.trade_setup || {};
    return {id: a.decision_id, title: `${a.mode || 'SHADOW'} · ${a.decision} · ${c.provider_symbol || 'contract not selected'} · ${a.created_at}`,
      line: c.option_type ? `${c.underlying} trigger: ${c.entry_trigger_level ?? (a.setup && a.setup.entry_trigger) ?? 'unavailable'} | Underlying invalidation: ${c.underlying_invalidation ?? 'unavailable'} | ${c.option_type} · strike ${c.strike} · expiry ${c.expiry}`
        : `${c.display_name || c.provider_symbol} · underlying chart · no option selected. Index volume and VWAP may be unavailable.`,
      // the shell's Contract quick view request (desk-quick-view.js contractOf shape)
      contract: c.provider_symbol ? {symbol: c.provider_symbol, exchange: c.option_type ? 'NFO' : (c.exchange || 'NSE'), label: c.display_name || c.provider_symbol,
        underlying: c.underlying || null, kind: c.option_type ? 'OPTION' : null} : null};
  })};
}

module.exports = {isEntryAlert, entryAlertsView};
