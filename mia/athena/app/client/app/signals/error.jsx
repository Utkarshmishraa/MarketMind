'use client';

import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Error({ error, reset }) {
  return (
    <RouteBoundaryState
      title="Signals"
      message="Signal performance failed to load"
      detail={error?.message || 'The signal performance proxy did not return data.'}
      tone="danger"
      actionLabel="Retry"
      onAction={reset}
    />
  );
}