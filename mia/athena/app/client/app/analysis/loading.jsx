import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Loading() {
  return (
    <RouteBoundaryState
      title="Analysis"
      message="Loading technical analysis and decision context…"
      detail="The page will hydrate the same analysis modal used across tickers and holdings."
      tone="neutral"
    />
  );
}