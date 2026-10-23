import PaperLedger from '@/components/paper-ledger/PaperLedger';
import {routeMetadata} from '@/components/shell/nav';

export const metadata = routeMetadata('/paper-ledger');   // T-1399: Backtest · Paper

export default function PaperLedgerPage() {
  return <PaperLedger />;
}
