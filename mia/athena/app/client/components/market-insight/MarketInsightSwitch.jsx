import MarketInsightV2 from './v2/MarketInsightV2';
import { parseDeepLink } from './v2/model';

/** The single supported Market insight page. Legacy /insight and mi=v1 URLs resolve to this layout. */
export default function MarketInsightSwitch({ searchParams = {} }) {
  return <MarketInsightV2 initial={parseDeepLink(searchParams)} />;
}
