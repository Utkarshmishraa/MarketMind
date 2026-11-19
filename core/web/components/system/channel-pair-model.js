// T-4238 (owner 19 Nov 2026): System > Settings > "Pair the channel extension". The app makes its OWN local token on first use (no file to
// create by hand, nothing from Telegram) and the owner's Chrome extension takes it from this page: the page posts it to ITSELF (same
// origin only) and the extension's small content script on this page stores it and answers. No extension answering is said in words, and
// the token can be copied and pasted into the extension's options instead. Pure words and message shapes; no fetching.
export const PAIR_REQUEST = 'marketmind-channel-pair';
export const PAIR_ANSWER = 'marketmind-channel-paired';
export const CARD_ID = 'channel-pair';
export const CARD_TITLE = 'Pair the channel extension';
export const TOKEN_SHAPE = /^[0-9a-f]{64}$/;

export const INTRO = 'The Chrome extension that reads the one Telegram channel you open in web.telegram.org needs this app\'s own local token. '
  + 'It is made here, on first use, and kept in the app\'s data folder; it is not a Telegram login or key. Only you can make it.';

/** The message the page posts to itself for the extension (null when the token is not a token). */
export function pairMessage(token, origin) {
  return TOKEN_SHAPE.test(String(token || '')) && /^https?:\/\//.test(String(origin || '')) ? {type: PAIR_REQUEST, token, app: origin} : null;
}

/** True for the extension's answer: from this page itself, with its own type. */
export function isPairAnswer(event, win) {
  return Boolean(event && win && event.source === win && event.origin === win.location.origin && event.data && event.data.type === PAIR_ANSWER);
}

/** What the card says now. state: idle | making | waiting | paired | unanswered | failed. */
export function pairWords(state, detail = '') {
  const words = {
    idle: 'Not paired from this page yet. Press the button, then open the channel in web.telegram.org.',
    making: 'Making the token...',
    waiting: 'Token ready. Waiting for the extension to take it...',
    paired: 'Paired: the extension has the token. Open the channel in web.telegram.org; its toolbar badge says what it is doing.',
    unanswered: 'No extension answered. Load it first (chrome://extensions > Developer mode > Load unpacked > tools/channel-extension), or copy the token below and paste it in the extension\'s options.',
    failed: detail ? `The token could not be made: ${detail}` : 'The token could not be made.',
  };
  return words[state] || words.idle;
}
