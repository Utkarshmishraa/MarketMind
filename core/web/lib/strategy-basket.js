// T-4070: the owner's basket of Strategy ideas (the ideas service's strategy-basket route): a saved plan inside MarketMind.
// Nothing here contacts the broker or places, changes or cancels an order. The browser's POST goes through the app's
// write proxy like every ideas write (lib/service-write-routes); the path is named once, here.
import {ideasBaseUrl} from '@/lib/backend-transport';

export const BASKET_PATH = '/api/ideas/strategy-basket';

/** The basket's address through the app's ideas proxy. */
export const basketUrl = () => `${ideasBaseUrl()}${BASKET_PATH}`;

/** Save the Strategy idea of one alert to the basket; resolves with the service's answer, throws a plain message. */
export async function addToBasket(alertId) {
  const r = await fetch(basketUrl(), {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({alert_id: alertId})});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
  return d;
}
