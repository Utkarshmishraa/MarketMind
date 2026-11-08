// T-1574 / T-1645: what the pages that still use the shared desk modules read (Backtest's alert review, test-day runs and
// setup tabs, Trades' day-vs-ideas card): the row model (desk-model.js), the formatters (desk-format.js) and the Review
// sections (desk-review.js), imported, never copied (T-1745: they live in lib/desk-logic), and the ONE URL rule: the ideas
// service is reached only through the app's orchestrator proxy (lib/backend-transport orchestratorBaseUrl), resolved at
// call time. T-3266: was components/desk/desk-core.js + desk-reads.js; the Desk itself is one prepared read
// (components/desk/DeskView.jsx) and reads none of this.
import deskModel from './desk-logic/desk-model.js';
import deskFormat from './desk-logic/desk-format.js';
import deskReview from './desk-logic/desk-review.js';
import deskSources from './desk-logic/desk-sources.js';
import {orchestratorBaseUrl} from './backend-transport';

export const M = deskModel;
export const F = deskFormat;
export const REVIEW = deskReview;

export const deskUrl = path => `${orchestratorBaseUrl()}${path}`;
/** An ideas API path under API_BASE through the proxy: deskApi('/picks'); deskApi() is the base itself. */
export const deskApi = (path = '') => deskUrl(`${deskSources.API_BASE}${path}`);
/** the React Query key prefix of the ideas reads these pages make (Backtest's review re-reads under it) */
export const DESK_KEY = 'react-desk';
