// MarketMind channel extension: content script on web.telegram.org (T-4238, owner 19 Nov 2026).
// It only LOOKS at the page: a MutationObserver and plain DOM reads (reader.js). It never clicks, types, sends, scrolls, marks
// anything read or opens another chat. It does nothing on any chat but the one named in the options. Each NEW message (an id
// above everything on the page when the channel was opened) is handed to background.js, which posts it to the app; a message it
// already sent whose text then changes (the channel edited it) is sent again, marked edited, and the app updates it by its id. It
// sends only inside the window the app answers (cash open + 5 min to the F&O close - 15 min, from the app's session owner); the app
// checks the window again and keeps a post received outside it only as a "late read".
(function () {
  'use strict';
  const R = globalThis.MarketMindChannelReader;
  const POLL_MS = 5000;          // the page is looked at least this often (a chat switch changes the address too)
  const WINDOW_MS = 60000;       // the window is asked once a minute (this is also the extension's heartbeat)
  const DEBOUNCE_MS = 400;

  let settings = { channelTitle: '' };
  let windowOpen = false;
  let windowWords = 'The window has not been asked yet.';
  let active = false;            // true while the open chat is the configured channel and the reader is trusted
  let baseline = 0;
  let sent = 0;                  // messages handed to the app (a count for the badge)
  let errorAt = 0;               // when a post last failed to reach the app
  let lastState = '';
  const seen = new Set();        // every new id looked at (sent or not): never looked at twice
  const sentText = new Map();    // id -> the text last sent, to notice an edit

  function ask(message) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(message, (reply) => resolve(chrome.runtime.lastError ? { error: 'unreachable' } : reply || { error: 'unreachable' }));
      } catch (e) {
        resolve({ error: 'unreachable' });
      }
    });
  }

  function show(state, words) {
    const key = `${state}|${words}`;
    if (key === lastState) return;
    lastState = key;
    ask({ type: 'status', state, words });
  }

  async function askWindow() {
    const w = await ask({ type: 'window' });
    if (w.error === 'not_set_up') { windowOpen = false; windowWords = 'Not paired: press Pair the channel extension on the app\'s System > Settings page, or paste the token in the options.'; }
    else if (w.error) { windowOpen = false; windowWords = 'The MarketMind app is not reachable or refused the token.'; }
    else { windowOpen = Boolean(w.in_window); windowWords = w.reason || ''; }
    evaluate();
  }

  function post(p, title, edited) {
    const { id_number: _drop, ...message } = p;
    message.at = message.at || new Date().toISOString();      // no time on the page: the moment it was first seen (a new message)
    message.chat = title.slice(0, 120);
    if (edited) message.edited = true;
    sentText.set(p.post_id, p.text);
    ask({ type: 'post', post: message }).then((r) => {
      if (r && r.error) errorAt = Date.now();
      else { if (!edited) sent += 1; errorAt = 0; }
      evaluate();
    });
  }

  /** Decide what the page is, update the badge, and send any new or edited message. */
  function evaluate() {
    if (!settings.channelTitle) { active = false; show('setup', 'Open the extension options and enter the channel name.'); return; }
    const client = R.detectClient(document);
    let titles = client ? R.chatTitles(document, client) : [];
    if (!client) {
      // a title with no messages is a chat that is still loading; messages with no title is a page this reader cannot read
      for (const name of Object.keys(R.SELECTORS)) titles = titles.concat(R.chatTitles(document, name));
      const anyMessages = Object.keys(R.SELECTORS).some((n) => document.querySelector(R.SELECTORS[n].messages[0]));
      active = false;
      if (anyMessages && !titles.length) { show('selectors', 'Selectors need updating: the page shows messages but the chat title cannot be read.'); return; }
      if (titles.length && R.titleMatches(titles, settings.channelTitle)) { show('selectors', 'Selectors need updating: the channel is open but its messages cannot be read.'); return; }
      show('not_on_channel', 'Not on the channel: open it in web.telegram.org.');
      return;
    }
    if (!R.titleMatches(titles, settings.channelTitle)) { active = false; show('not_on_channel', 'Not on the channel: this chat is not the one set in the options.'); return; }
    const test = R.selfTest(document);
    if (!test.ok) { active = false; show('selectors', `Selectors need updating: ${test.problems.join('; ')}.`); return; }
    const posts = R.readAll(document, client);        // only what the page has rendered: the page is never scrolled
    const title = titles[0] || settings.channelTitle;
    if (!active) { active = true; baseline = R.highestId(posts); seen.clear(); sentText.clear(); }
    for (const p of R.newPosts(posts, baseline, seen)) {
      seen.add(p.post_id);
      baseline = Math.max(baseline, p.id_number);
      if (windowOpen) post(p, title, false);             // outside the window nothing is sent
    }
    if (windowOpen) for (const p of R.editedPosts(posts, sentText)) post(p, title, true);
    if (errorAt && Date.now() - errorAt < 120000) show('unreachable', 'The MarketMind app did not take a message: it is not reachable or refused the token.');
    else if (windowOpen) show('reading', `Reading the channel (${sent} message${sent === 1 ? '' : 's'} sent today).`);
    else show('outside', windowWords || 'Outside the watch window: nothing is read.');
  }

  let timer = null;
  const soon = () => { clearTimeout(timer); timer = setTimeout(evaluate, DEBOUNCE_MS); };

  function start() {
    chrome.storage.local.get(['channelTitle'], (v) => {
      settings = { channelTitle: String((v && v.channelTitle) || '').trim() };
      evaluate();
    });
    chrome.storage.onChanged.addListener((changes) => {
      if (changes.channelTitle) { settings.channelTitle = String(changes.channelTitle.newValue || '').trim(); active = false; evaluate(); }
      if (changes.token || changes.baseUrl) askWindow();   // just paired: ask the app at once
    });
    new MutationObserver(soon).observe(document.documentElement, { childList: true, subtree: true, characterData: true });   // an edit changes text
    window.addEventListener('hashchange', () => { active = false; soon(); });
    setInterval(evaluate, POLL_MS);
    setInterval(askWindow, WINDOW_MS);
    askWindow();
  }

  if (R) start();
})();
