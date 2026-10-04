import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Loading() {
  return (
    <RouteBoundaryState
      title="Research Chat"
      message="Loading knowledge search…"
      detail="The page is wiring market research context and indexed evidence."
    />
  );
}