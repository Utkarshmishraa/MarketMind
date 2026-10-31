// T-1574 (owner 24 Oct 2026: the Desk moves into the web app, staged): the React Desk runs the Desk's OWN pure logic,
// imported, never copied: the row model and case steps (desk-model.js), the ticket and fact-card builders (desk-view.js),
// the formatters (desk-format.js), the quick-view contract (desk-quick-view.js), the AI-note queue (desk-ai.js), the
// Review sections (desk-review.js), the tour (desk-tour.js), the NIFTY drawer's bias (desk-watch.js), the Size card
// (size-view.js) and the Against the plan line (against-plan.js). Only the React
// rendering lives in this folder. Every module here is a UMD file whose
// pure part runs under a bundler (module.exports); T-1745: they live in lib/desk-logic, inside the web image
// (tests/ops/test_t1745_web_imports_stay_in_image.py).
import deskModel from '../../lib/desk-logic/desk-model.js';
import deskView from '../../lib/desk-logic/desk-view.js';
import deskFormat from '../../lib/desk-logic/desk-format.js';
import deskQuickView from '../../lib/desk-logic/desk-quick-view.js';
import deskAi from '../../lib/desk-logic/desk-ai.js';
import deskReview from '../../lib/desk-logic/desk-review.js';
import deskWatch from '../../lib/desk-logic/desk-watch.js';
import deskTour from '../../lib/desk-logic/desk-tour.js';
import sizeView from '../../lib/desk-logic/size-view.js';
import againstPlan from '../../lib/desk-logic/against-plan.js';
import {isTrustedAppHostname, orchestratorBaseUrl} from '@/lib/backend-transport';

export const M = deskModel;
export const V = deskView;
export const F = deskFormat;
export const contractOf = deskQuickView.contractOf;
export const AI = deskAi;
export const REVIEW = deskReview;
export const WATCH = deskWatch;
export const TOUR = deskTour;   // T-1607: the first-run tour's steps and its offer rule
export const SIZE = sizeView;   // T-2507: the Size card (money needed per lot; limits only, never a suggested size)
export const PLAN = againstPlan;   // T-2507: the idea against the day's NIFTY plan (one line)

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

/** The Desk's read-only rule: a screen that is neither this PC nor the owner's Tailscale link acts on nothing. Owner
 *  25 Oct: approves through https://utkarsh-1.tailfa041a.ts.net, also from the phone when away. The server decides for
 *  real (lib/host-guard.mjs trustedWriter: this PC, or Tailscale Serve's signed-in login); this only hides buttons that
 *  would be refused. T-1917: also read-only when this web server says so for this request (/api/shell/machine
 *  readOnly, e.g. a tester's Tailscale login). */
export function deskReadOnly(win, machine = null) {
  if (!win || machine?.readOnly === true) return true;
  return !isTrustedAppHostname(win.location?.hostname);
}
