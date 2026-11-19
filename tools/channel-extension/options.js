// Options page of the MarketMind channel reader (T-4238): the channel name, the app address and the channel token, kept in
// chrome.storage.local on this PC only. The token field is never filled back in (a saved token shows as "saved").
'use strict';

const $ = (id) => document.getElementById(id);
const say = (text) => { $('result').textContent = text; };

chrome.storage.local.get(['channelTitle', 'baseUrl', 'token'], (v) => {
  $('channel').value = (v && v.channelTitle) || '';
  $('base').value = (v && v.baseUrl) || 'http://127.0.0.1:4000';
  if (v && v.token) $('token').placeholder = 'paired (paste a new one to replace it)';
});

$('save').addEventListener('click', () => {
  const update = { channelTitle: $('channel').value.trim(), baseUrl: $('base').value.trim().replace(/\/+$/, '') || 'http://127.0.0.1:4000' };
  if ($('token').value.trim()) update.token = $('token').value.trim();
  chrome.storage.local.set(update, () => {
    $('token').value = '';
    say('Saved. Open the channel in web.telegram.org: the toolbar badge says what the reader is doing.');
  });
});

$('test').addEventListener('click', () => {
  say('Asking the app...');
  chrome.runtime.sendMessage({ type: 'test' }, (reply) => {
    if (chrome.runtime.lastError || !reply) return say('The reader could not ask the app.');
    if (reply.error === 'not_set_up') return say("Not paired yet: press Pair the channel extension on the app's System > Settings page.");
    if (reply.error === 'http_401') return say('The app refused the token: pair again on System > Settings.');
    if (reply.error === 'http_503') return say('The app has no token yet: press Pair the channel extension on System > Settings (or the AI service is off).');
    if (reply.error) return say('The app is not reachable at that address.');
    say(`Connected. ${reply.reason || ''} Window today: ${reply.start || 'none'} to ${reply.end || 'none'}.`);
  });
});
