// T-1574 / T-1645: what the pages that still use the shared desk modules read (Backtest's alert review and test-day
// runs, Trades' day-vs-ideas card): the day facts (desk-day.js dayReviewView), the formatters (desk-format-core.js) and
// the Review sections (desk-review.js), imported, never copied, and the ONE URL rule: the ideas service is reached only
// through the app's orchestrator proxy (lib/backend-transport ideasBaseUrl), resolved at call time. T-3266: the
// Desk itself is one prepared read (components/desk/DeskView.jsx) and reads none of this; the old row model
// (desk-model.js, desk-format.js, desk-sources.js) is deleted with it.
import deskDay from './desk-logic/desk-day.js';
import deskFormat from './desk-logic/desk-format-core.js';
import deskReview from './desk-logic/desk-review.js';
import {ideasBaseUrl} from './backend-transport';

export const DAY = deskDay;
export const F = deskFormat;
export const REVIEW = deskReview;

const API_BASE = '/api/ideas';
export const deskUrl = (path: string): string => `${ideasBaseUrl()}${path}`;
/** An ideas API path through the proxy: deskApi('/picks'); deskApi() is the base itself. */
export const deskApi = (path = ''): string => deskUrl(`${API_BASE}${path}`);
/** the React Query key prefix of the ideas reads these pages make (Backtest's review re-reads under it) */
export const DESK_KEY = 'react-desk';
