import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Loading() {
  return (
    <RouteBoundaryState
      title="Backtesting"
      message="Loading backtest history…"
      detail="Recent runs will appear here once the backend proxy responds."
    />
  );
}