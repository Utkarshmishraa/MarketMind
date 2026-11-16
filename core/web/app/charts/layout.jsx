import {routeMetadata} from '@/components/shell/nav';

import { ChartConfigProvider } from '@/components/chart/chart-config';
import { loadConfigContext } from '@/lib/config-context';

// The chart labels the closing-auction freeze, next session on a holiday, and quote-stale limit from core's config
// (session schedule, holiday calendar, ideas.yaml stale limit): the Orchestrator's config/context answer, read on each
// request (T-1208; every page renders per request, app/layout.jsx) and never hard-coded.
export const metadata = routeMetadata('/charts');

export default async function ChartLayout({ children }) {
  const config = await loadConfigContext();
  return <ChartConfigProvider config={config}>{children}</ChartConfigProvider>;
}
