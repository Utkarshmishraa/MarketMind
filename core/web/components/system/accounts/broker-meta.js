// The broker accounts' fixed words: each broker's name and default MCP server, the empty add form and the card's help.
import {istDate} from '@/lib/ist-format';

export const BROKER_META = Object.freeze({
  zerodha: {label: 'Zerodha', defaultMcp: 'https://mcp.kite.trade/sse', hint: 'Remote SSE endpoint (default: https://mcp.kite.trade/sse)'},
  groww: {label: 'Groww', defaultMcp: 'groww-mcp-server', hint: 'Groww MCP server name (default: groww-mcp-server)'},
});
export const brokerMeta = broker => BROKER_META[broker] || BROKER_META.zerodha;

export const EMPTY_FORM = Object.freeze({nickname: '', broker: 'zerodha', mcpServer: ''});

/** The card's help, one glance row each; the sentence opens in the drawer. */
export const ACCOUNT_HELP = Object.freeze([
  {key: 'connect', label: 'How accounts connect', value: 'Read-only link', title: 'Broker connections',
    sentence: 'Switch between Zerodha and Groww accounts through MCP. No credentials are stored here: only the account nickname and the MCP server name.'},
  {key: 'funds', label: 'Mutual funds', value: 'Counted in holdings', title: 'Mutual funds in portfolio analysis',
    sentence: 'Portfolio analysis includes your mutual funds when a fund snapshot is in the Zerodha data folder or the funds are in your holdings snapshot. Zerodha and Groww fund snapshots are both read.'},
]);

/** "Added 8 Nov 2026" (the IST day) of an account, or ''. */
export function addedText(at) {
  const day = at ? istDate(at) : '';
  return day ? `Added ${day}` : '';
}

/** The sync result's words: "12 holdings synced from zerodha via MCP", or the error. */
export function syncWords(result, account) {
  if (!result) return '';
  if (result.error) return result.error;
  const via = result.source === 'mcp' ? ' via MCP' : result.source === 'kite_api' ? ' via Kite API' : '';
  return `${result.synced || 0} holdings synced from ${result.broker || account.broker}${via}`;
}
