// MarketMind channel extension: the pairing script, run only on the MarketMind app's own System page (manifest content_scripts).
// System > Settings > "Pair the channel extension" posts the app's own local token to THIS page (same origin only); this script checks the
// message really came from the page itself, stores the token and the app's address in chrome.storage.local and answers the page. It reads
// nothing else, sends nothing anywhere and has no access to Telegram. The token is the app's own: no Telegram credential exists.
(function (root) {
  'use strict';
  const REQUEST = 'marketmind-channel-pair';
  const ANSWER = 'marketmind-channel-paired';
  const TOKEN = /^[0-9a-f]{64}$/;

  /** What to store for a pairing message, or null when the message is not a pairing from this page itself. */
  function pairingFrom(event, win) {
    if (!event || !win || event.source !== win || event.origin !== win.location.origin) return null;
    const d = event.data;
    if (!d || d.type !== REQUEST || typeof d.token !== 'string' || !TOKEN.test(d.token)) return null;
    if (typeof d.app !== 'string' || d.app !== win.location.origin) return null;            // the app address is the page's own origin
    return { token: d.token, baseUrl: d.app };
  }

  /** Handle one message: store the pairing and answer the page. Returns true when it paired. */
  function handle(event, win, storage) {
    const pairing = pairingFrom(event, win);
    if (!pairing) return false;
    storage.set(pairing, () => win.postMessage({ type: ANSWER }, win.location.origin));
    return true;
  }

  const api = { REQUEST, ANSWER, pairingFrom, handle };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof chrome !== 'undefined' && chrome.storage && root.addEventListener) {
    root.addEventListener('message', (event) => handle(event, root, chrome.storage.local));
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
