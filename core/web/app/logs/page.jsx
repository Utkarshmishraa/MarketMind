import LogsPage from '@/components/logs/LogsPage';
import {routeMetadata} from '@/components/shell/nav';

export const metadata = routeMetadata('/logs');   // T-3414: System · Logs

// T-3414 (owner 12 Nov 2026): every service's logs in one place, owner only (the read is owner-private at the front door)
export default function LogsRoute() {
  return <LogsPage />;
}
