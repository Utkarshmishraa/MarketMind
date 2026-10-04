import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Loading() {
  return (
    <RouteBoundaryState
      title="Portfolio"
      message="Loading your portfolio…"
      detail="Holdings are stored locally in this browser."
    />
  );
}
