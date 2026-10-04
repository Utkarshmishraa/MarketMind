'use client';

import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Error({ error, reset }) {
  return (
    <RouteBoundaryState
      title="Research Chat"
      message="Knowledge search failed"
      detail={error?.message || 'The chat/search proxy did not return results.'}
      tone="danger"
      actionLabel="Retry"
      onAction={reset}
    />
  );
}