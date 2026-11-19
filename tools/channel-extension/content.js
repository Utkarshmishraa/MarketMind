// MarketMind channel extension: content script on web.telegram.org (T-4238, owner 19 Nov 2026).
// It only LOOKS at the page: a MutationObserver and plain DOM reads (reader.js). It never clicks, types, sends, scrolls, marks
// anything read or opens another chat. It does nothing on any chat but the one named in the options. Each NEW message (an id
// above everything on the page when the channel was opened) is handed to background.js, which posts it to the app. It sends
// only inside the window the app answers (cash open + 5 min to the F&O close - 15 min, from the app's session owner); the app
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
  let sent = 0;
  let errorAt = 0;               // when a post last failed to reach the app
  let lastState = '';
  const seen = new Set();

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
    if (w.error === 'not_set_up') { windowOpen = false; windowWords = 'Open the extension options and paste the token.'; }
    else if (w.error) { windowOpen = false; windowWords = 'The MarketMind app is not reachable or refused the token.'; }
    else { windowOpen = Boolean(w.in_window); windowWords = w.reason || ''; }
    evaluate();
  }

  /** Decide what the page is, update the badge, and send any new message. */
  function evaluate() {
    if (!settings.channelTitle) { active = false; show('setup', 'Open the extension options and enter the channel name.'); return; }
    const client = R.detectClient(document);
    let title = client ? R.chatTitle(document, client) : '';
    if (!client) {
      // a title with no messages is a chat that is still loading; messages with no title is a page this reader cannot read
      for (const name of Object.keys(R.SELECTORS)) { title = title || R.chatTitle(document, name); }
      const anyMessages = Object.keys(R.SELECTORS).some((n) => document.querySelector(R.SELECTORS[n].messages[0]));
      active = false;
      if (anyMessages && !title) { show('selectors', 'Selectors need updating: the page shows messages but the chat title cannot be read.'); return; }
      if (title && R.titleMatches(title, settings.channelTitle)) { show('selectors', 'Selectors need updating: the channel is open but its messages cannot be read.'); return; }
      show('not_on_channel', 'Not on the channel: open it in web.telegram.org.');
      return;
    }
    if (!R.titleMatches(title, settings.channelTitle)) { active = false; show('not_on_channel', 'Not on the channel: this chat is not the one set in the options.'); return; }
    const test = R.selfTest(document);
    if (!test.ok) { active = false; show('selectors', `Selectors need updating: ${test.problems.join('; ')}.`); return; }
    const posts = R.readAll(document, client);
    if (!active) { active = true; baseline = R.highestId(posts); seen.clear(); }
    const fresh = R.newPosts(posts, baseline, seen);
    for (const p of fresh) {
      seen.add(p.post_id);
      baseline = Math.max(baseline, p.id_number);
      if (!windowOpen) continue;                          // outside the window nothing is sent
      const { id_number: _drop, ...post } = p;
      post.at = post.at || new Date().toISOString();      // no time on the page: the moment it was first seen (a new message)
      post.chat = title.slice(0, 120);
      ask({ type: 'post', post }).then((r) => {
        if (r && r.error) errorAt = Date.now();
        else { sent += 1; errorAt = 0; }
        evaluate();
      });
    }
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
    });
    new MutationObserver(soon).observe(document.documentElement, { childList: true, subtree: true });
    window.addEventListener('hashchange', () => { active = false; soon(); });
    setInterval(evaluate, POLL_MS);
    setInterval(askWindow, WINDOW_MS);
    askWindow();
  }

  if (R) start();
})();
