import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Loading() {
  return (
    <RouteBoundaryState
      title="Signals"
      message="Loading signal performance…"
      detail="This view summarizes the signal engine’s recent performance and calibration state."
    />
  );
}