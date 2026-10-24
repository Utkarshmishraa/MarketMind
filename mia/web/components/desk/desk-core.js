// T-1574 (owner 24 Oct 2026: the Desk moves into the web app, staged): the React Desk runs the Desk's OWN pure logic,
// imported, never copied: the row model and case steps (desk-model.js), the ticket and fact-card builders (desk-view.js),
// the formatters (desk-format.js), the quick-view contract (desk-quick-view.js), the AI-note queue (desk-ai.js), the
// Review sections (desk-review.js), the tour (desk-tour.js), the NIFTY drawer's bias and session plan (desk-watch.js) and the case file's Market
// context (context-panel.js). Only the React rendering lives in this folder. Every module here is a UMD file whose
// pure part runs under a bundler (module.exports); deploy/docker/compose.yaml copies each one into the web image
// (tests/ops/test_client_image_copies_desk_modules.py walks these imports).
import deskModel from '../../../orchestrator/dashboard/desk-model.js';
import deskView from '../../../orchestrator/dashboard/desk-view.js';
import deskFormat from '../../../orchestrator/dashboard/desk-format.js';
import deskQuickView from '../../../orchestrator/dashboard/desk-quick-view.js';
import deskAi from '../../../orchestrator/dashboard/desk-ai.js';
import deskReview from '../../../orchestrator/dashboard/desk-review.js';
import deskWatch from '../../../orchestrator/dashboard/desk-watch.js';
import contextPanel from '../../../orchestrator/dashboard/context-panel.js';
import deskTour from '../../../orchestrator/dashboard/desk-tour.js';
import {isLoopbackHostname, orchestratorBaseUrl} from '@/lib/backend-transport';

export const M = deskModel;
export const V = deskView;
export const F = deskFormat;
export const contractOf = deskQuickView.contractOf;
export const AI = deskAi;
export const REVIEW = deskReview;
export const WATCH = deskWatch;
export const CTX = contextPanel;
export const TOUR = deskTour;   // T-1607: the first-run tour's steps and its offer rule

// T-1645: the React Desk's ONE URL rule. The shared desk modules name Orchestrator service paths (M.API_BASE, SOURCES,
// the market-context and AI paths); the React Desk reaches them only through the app's orchestrator proxy
// (lib/backend-transport orchestratorBaseUrl, the prefix every other page reads and writes through; writes there go to
// the service-write proxy), never through the framed old Desk's same-origin paths, which retire with it
// (front-door-routes.json desk_frame). Resolved at call time (the browser's prefix, never the server's).
export const deskUrl = path => `${orchestratorBaseUrl()}${path}`;
/** An Orchestrator API path under M.API_BASE through the proxy: deskApi('/picks'); deskApi() is the base itself. */
export const deskApi = (path = '') => deskUrl(`${M.API_BASE}${path}`);
/** A desk-model.js SOURCES read through the proxy. */
export const deskSource = name => deskUrl(M.SOURCES[name].url);

/** The acknowledged / snoozed alert groups from GET /alerts/acks (the answer alert-acks.js reads). */
export function ackState(body, now) {
  const acks = new Map((Array.isArray(body?.acks) ? body.acks : []).filter(a => a && a.key != null).map(a => [String(a.key), a]));
  return {
    isAcked: g => Boolean(g && acks.get(String(g.id))?.acked),
    isSnoozed: id => {
      const a = acks.get(String(id));
      return Boolean(a && a.snoozed && a.snooze_until && Date.parse(a.snooze_until) > now && a.tier !== 'critical');
    },
  };
}

/** The Desk's read-only rule (desk-v2.js readOnly): a phone or a screen that is not on this PC acts on nothing. */
export function deskReadOnly(win) {
  if (!win) return true;
  const phone = typeof win.matchMedia === 'function' && win.matchMedia(`(max-width: ${M.SETTINGS.PHONE_MAX_WIDTH}px)`).matches;
  return phone || !isLoopbackHostname(win.location?.hostname);
}
