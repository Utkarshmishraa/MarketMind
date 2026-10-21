import InsightScreen from './InsightScreen';
import { parseDeepLink } from './model';

/** The single supported Market insight page. Legacy /insight and mi=v1 URLs resolve to this layout. */
export default function MarketInsightSwitch({ searchParams = {} }) {
  return <InsightScreen initial={parseDeepLink(searchParams)} />;
}
