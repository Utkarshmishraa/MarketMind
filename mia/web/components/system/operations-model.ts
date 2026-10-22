// T-1286: the System page owns the platform slice of GET /api/operations/board. Formatting and server-owned states
// stay in the established board mapper; this mapper only partitions AI from the seven platform service cards.
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {mapBoard} from '@/components/ai/model';

export function mapPlatformBoard(board: OpsBoard) {
  const mapped = mapBoard(board);
  return {
    header: mapped.header,
    cards: mapped.cards.filter((card) => card.id !== 'ai'),
    asOf: mapped.header.computedAt,
  };
}
