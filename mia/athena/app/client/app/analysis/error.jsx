'use client';

import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Error({ error, reset }) {
  return (
    <RouteBoundaryState
      title="Analysis"
      message="Analysis failed to load"
      detail={error?.message || 'The route could not load the requested symbol. Try again after the backend comes back.'}
      tone="danger"
      actionLabel="Retry"
      onAction={reset}
    />
  );
}