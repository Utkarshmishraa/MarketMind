// T-3660 (owner 16 Nov 2026: "new indices nowhere visible"): the Trades pickers suggest every recorded index (lib/indices.js,
// the one list): a symbol or contract box with list={INDEX_DATALIST_ID} offers NIFTY ... SENSEX50 as you type.
import {INDEX_LIST} from '@/lib/indices';

export const INDEX_DATALIST_ID = 'trades-index-list';

export default function IndexDatalist() {
  return <datalist id={INDEX_DATALIST_ID} data-testid="trades-index-list">
    {INDEX_LIST.map(i => <option key={i.symbol} value={i.symbol}>{i.label}</option>)}
  </datalist>;
}
