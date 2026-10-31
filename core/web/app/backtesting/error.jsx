'use client';

import RouteBoundaryState from '@/components/RouteBoundaryState';

export default function Error({ error, reset }) {
  return (
    <RouteBoundaryState
      title="Backtesting"
      message="Backtest page failed to load"
      detail={error?.message || 'The backtest proxy returned an error.'}
      tone="danger"
      actionLabel="Retry"
      onAction={reset}
    />
  );
}