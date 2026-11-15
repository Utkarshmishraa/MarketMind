import TradesPage from '@/components/trades/TradesPage';
import PortfolioPage from '@/components/portfolio/PortfolioPage';
import AfterMount from '@/components/ui/AfterMount';

// Owner 8 Nov 2026 (Trades rebuild): the one Trades page, on the trades service's one prepared read. T-910: it mounts
// after hydration behind a stable placeholder. T-3633: Trades > Holdings (?tab=holdings) is the Kite holdings view (the
// old /portfolio page, deleted).
export default async function TradesRoute({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'holdings') return <PortfolioPage />;
  return <AfterMount placeholder={<div data-testid="pt-placeholder" aria-busy="true" />}><TradesPage /></AfterMount>;
}
