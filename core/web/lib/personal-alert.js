"use strict";

// T-1184 (owner 24 Oct, spec 7.1): the ONE rule for "this alert is about the owner's own position" (Trades' alerts card,
// components/personal/trade-alerts.js; it lived in the Desk's row model, which never used it): a PERSONAL_TRADE
// event, one naming a Tracker position id, or an idea alert the feed stamped held_link_id (the owner had entered that
// idea at the event time, alert_budget.mark_held_ideas). Category TRADE alone is not enough: it also carries the
// Orchestrator's own decision deliveries (orchestrator/api.py deliver_outbox) and approved-idea monitoring events, which
// are MIA's ideas, not the owner's trades (batch 2 review #7).
// T-1697: its own file so Trades reads this one line, not the whole Desk row model (~38 KB gzip source with desk-format).
const isPersonalAlert = g => {
  const a = (g && g.latest) || {};
  return String(a.category || '').toUpperCase() === 'PERSONAL_TRADE' || Boolean(a.position_id) || Boolean(a.held_link_id);
};

module.exports = {isPersonalAlert};
