// MarketMind channel extension: background service worker (T-4238). The ONLY place that talks to the network, and only to the
// MarketMind app set in the options (never to Telegram). Two calls, both with the owner's local channel token as a Bearer header:
//   GET  <app>/api/ideas/channel/window   may the extension read now? (the app's session owner decides; also the heartbeat)
//   POST <app>/api/ideas/channel/ingest   one new message of the one channel (id, time, text, reply id, image link)
// The token is read from chrome.storage.local (pasted in the options), sent only in the Authorization header and never logged.
'use strict';

const BADGE = {
  reading: { text: 'ON', color: '#1a7f37' },
  outside: { text: 'WAIT', color: '#6e7781' },
  not_on_channel: { text: 'OFF', color: '#6e7781' },
  selectors: { text: 'FIX', color: '#cf222e' },
  unreachable: { text: 'ERR', color: '#cf222e' },
  setup: { text: 'SET', color: '#bf8700' },
};

async function settings() {
  const v = await chrome.storage.local.get(['baseUrl', 'token']);
  return { baseUrl: String(v.baseUrl || 'http://127.0.0.1:4000').trim().replace(/\/+$/, ''), token: String(v.token || '').trim() };
}

async function call(method, path, body) {
  const { baseUrl, token } = await settings();
  if (!token) return { error: 'not_set_up' };
  try {
    const res = await fetch(`${baseUrl}${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      credentials: 'omit',
    });
    if (!res.ok) return { error: `http_${res.status}` };
    return await res.json();
  } catch (e) {
    return { error: 'unreachable' };
  }
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (!message || typeof message.type !== 'string') return false;
  if (message.type === 'status') {
    const badge = BADGE[message.state] || BADGE.setup;
    const tabId = sender.tab && sender.tab.id;
    if (tabId !== undefined) {
      chrome.action.setBadgeText({ tabId, text: badge.text });
      chrome.action.setBadgeBackgroundColor({ tabId, color: badge.color });
      chrome.action.setTitle({ tabId, title: `MarketMind channel: ${message.words || message.state}` });
    }
    reply({ ok: true });
    return false;
  }
  if (message.type === 'window') {
    call('GET', '/api/ideas/channel/window').then(reply);
    return true;
  }
  if (message.type === 'post') {
    call('POST', '/api/ideas/channel/ingest', message.post).then(reply);
    return true;
  }
  if (message.type === 'test') {   // the options page's "Test connection"
    call('GET', '/api/ideas/channel/window').then(reply);
    return true;
  }
  return false;
});
