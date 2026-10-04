// AIAD (MarketMind AI platform) owns AI, knowledge and evidence search. MIA links to it.
// 127.0.0.1 rather than localhost: Windows browsers may try IPv6 first, which WSL does not serve.
export const AIAD_URL = (process.env.NEXT_PUBLIC_AIAD_URL || 'http://127.0.0.1:3100').replace(/\/$/, '');

export function aiadKnowledgeUrl(symbol = '') {
  const clean = /^[A-Za-z0-9 .&_-]{1,40}$/.test(symbol || '') ? symbol.trim().toUpperCase() : '';
  return `${AIAD_URL}/?tab=knowledge${clean ? `&symbol=${encodeURIComponent(clean)}` : ''}`;
}
