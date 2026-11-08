import TradesPage from '@/components/trades/TradesPage';
import AfterMount from '@/components/ui/AfterMount';

// Owner 8 Nov 2026 (Trades rebuild): the one Trades page, on the trades service's one prepared read. T-910: it mounts
// after hydration behind a stable placeholder.
export default function PersonalTradesPage() {
  return <AfterMount placeholder={<div data-testid="pt-placeholder" aria-busy="true" />}><TradesPage /></AfterMount>;
}
