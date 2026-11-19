// @vitest-environment node
// T-4238 (owner 19 Nov 2026): System > Settings > "Pair the channel extension". The app makes its OWN local token on first use; the owner's
// Chrome extension takes it from the page by itself (a message the page posts to itself) or the owner copies it into the extension's
// options. The pairing write is an owner write like any other (no exception at the front door). Behaviour only; fixture headers, no network.
import {afterEach, describe, expect, it} from 'vitest';
import {NextRequest} from 'next/server';
import {renderToStaticMarkup} from 'react-dom/server';
import {middleware} from '../middleware.js';
import {PEER_HEADER, PEER_LOCAL, PEER_OTHER} from '../lib/peer-trust.mjs';
import {screenGuardHits} from '../lib/plain-words';
import {PairBody, PairDetail} from '../components/system/ChannelPairCard';
import {CARD_TITLE, INTRO, PAIR_ANSWER, PAIR_REQUEST, isPairAnswer, pairDetail, pairMessage, pairWords} from '../components/system/channel-pair-model';

const TOKEN = 'b'.repeat(64);
const props = (over = {}) => ({state: 'idle', token: '', detail: '', shown: false, copyState: 'idle', onPair() {}, onRotate() {}, onCopy() {}, onShow() {}, ...over});

describe('T-4238 the pairing card', () => {
  it('posts the token to the page itself, only for a real token and an http origin', () => {
    expect(pairMessage(TOKEN, 'http://127.0.0.1:4000')).toEqual({type: PAIR_REQUEST, token: TOKEN, app: 'http://127.0.0.1:4000'});
    expect(pairMessage('short', 'http://127.0.0.1:4000')).toBeNull();
    expect(pairMessage(TOKEN, 'chrome-extension://x')).toBeNull();
    expect(pairMessage(undefined, undefined)).toBeNull();
  });

  it('takes the extension\'s answer only from this page itself', () => {
    const win = {location: {origin: 'http://127.0.0.1:4000'}};
    expect(isPairAnswer({source: win, origin: win.location.origin, data: {type: PAIR_ANSWER}}, win)).toBe(true);
    expect(isPairAnswer({source: {}, origin: win.location.origin, data: {type: PAIR_ANSWER}}, win)).toBe(false);
    expect(isPairAnswer({source: win, origin: 'https://evil.example', data: {type: PAIR_ANSWER}}, win)).toBe(false);
    expect(isPairAnswer({source: win, origin: win.location.origin, data: {type: 'other'}}, win)).toBe(false);
    expect(isPairAnswer(null, win)).toBe(false);
  });

  it('keeps the card face to a few words and puts the longer words in the drawer', () => {
    for (const state of ['idle', 'making', 'waiting', 'paired', 'unanswered', 'failed']) expect(pairWords(state).split(/\s+/).length, state).toBeLessThanOrEqual(6);
    expect(pairWords('paired')).toBe('Paired with the extension.');
    expect(pairDetail('idle')).toMatch(/open the channel in web\.telegram\.org/);
    expect(pairDetail('waiting')).toMatch(/offered to the extension/);
    expect(pairDetail('unanswered')).toMatch(/Load unpacked/);
    expect(pairDetail('unanswered')).toMatch(/paste it in the extension/);
    expect(pairDetail('failed', 'View only from this device')).toBe('The token could not be made: View only from this device');
    expect(INTRO).toMatch(/not a Telegram login or key/);
    expect(renderToStaticMarkup(<PairDetail state="idle" detail="" />)).toContain('made here, on first use');
    expect(CARD_TITLE).toBe('Pair the channel extension');
  });

  it('draws the button, hides the token until asked, and offers a new one only once there is a token', () => {
    const idle = renderToStaticMarkup(<PairBody {...props()} />);
    expect(idle).toContain('Pair the channel extension');
    expect(idle).not.toContain('channel-pair-rotate');
    expect(idle).not.toContain(TOKEN);
    const made = renderToStaticMarkup(<PairBody {...props({state: 'waiting', token: TOKEN})} />);
    expect(made).not.toContain(TOKEN);                                                  // masked
    expect(made).toContain('Make a new token');
    expect(made).toContain('data-control="channel-token-copy"');
    expect(renderToStaticMarkup(<PairBody {...props({state: 'paired', token: TOKEN, shown: true})} />)).toContain(TOKEN);
    expect(renderToStaticMarkup(<PairBody {...props({state: 'making'})} />)).toContain('disabled');
  });

  it('puts no internal code, path or ticket id on screen', () => {
    const text = renderToStaticMarkup(<PairBody {...props({state: 'unanswered', token: TOKEN})} />).replace(/<[^>]+>/g, ' ');
    expect(screenGuardHits(text.replace(/chrome:\/\/extensions/g, 'extensions page').replace(/tools\/channel-extension/g, 'the extension folder'))).toEqual([]);
  });
});

// ---- the front door ----
const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const PAIR = '/api/ideas/channel/pair';
const BEARER = 'Bearer 0123456789abcdef0123456789abcdef';
const EXTENSION = {origin: 'chrome-extension://abcdefghijklmnopabcdefghijklmnop', 'sec-fetch-site': 'cross-site'};

const call = (pathname, {host = '127.0.0.1:4000', peer = PEER_LOCAL, login, headers = {}} = {}) => {
  const scheme = host.endsWith('.ts.net') ? 'https' : 'http';
  const h = new Headers({host, 'content-type': 'application/json', ...headers});
  if (peer) h.set(PEER_HEADER, peer);
  if (login) h.set('tailscale-user-login', login);
  return new NextRequest(new URL(pathname, `${scheme}://${host}`), {method: 'POST', headers: h, body: '{}'});
};

afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; });

describe('T-4238 pairing is an owner write like any other, with no exception', () => {
  it('a viewer, a backend container and a tester get 403; the owner reaches the write proxy', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const who of [{peer: PEER_OTHER}, {peer: null}, {host: TS}, {host: TS, login: 'friend@example.com'}]) {
      const response = await middleware(call(PAIR, who));
      expect(response.status, JSON.stringify(who)).toBe(403);
    }
    for (const who of [{}, {host: TS, login: OWNER}]) {
      const response = await middleware(call(PAIR, who));
      expect(response.status).toBe(200);
      expect(new URL(response.headers.get('x-middleware-rewrite')).pathname).toBe('/api/service-write/ideas/channel/pair');
    }
  });

  it('is refused from a foreign origin even with a Bearer token: only the ingest path has the exception', async () => {
    const response = await middleware(call(PAIR, {headers: {authorization: BEARER, ...EXTENSION}}));
    expect(response.status).toBe(403);
  });
});
