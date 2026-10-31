import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Loading() {
  return (
    <RouteBoundaryState
      title="Portfolio"
      message="Loading your portfolio…"
      detail="Trades · Holdings: Kite holdings and your imported list."
    />
  );
}
