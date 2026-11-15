import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Loading() {
  return (
    <RouteBoundaryState
      title="Research"
      message="Loading Research…"
      detail="Recent runs will appear here once the backend proxy responds."
    />
  );
}