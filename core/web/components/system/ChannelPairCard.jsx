'use client';
// T-4238 (owner 19 Nov 2026): System > Settings > "Pair the channel extension". One button makes (or reads) the app's own local token and
// hands it to the owner's Chrome extension by itself; the token can also be shown and copied for the extension's options. Owner only
// (System is the owner's page and the pairing write is refused to anyone else at the front door). No Telegram credential exists.
import {useEffect, useRef, useState} from 'react';
import FactRows from '@/components/ui/FactRows';
import {copyPlainText} from '@/lib/clipboard';
import {usePairChannel} from '@/hooks/useChannelPair';
import {CARD_ID, CARD_TITLE, INTRO, isPairAnswer, pairDetail, pairMessage, pairWords} from './channel-pair-model';

const ANSWER_WAIT_MS = 2500;   // how long the page waits for the extension to answer before it says none did

/** The drawer: what this is, and what to do at this step. */
export function PairDetail({state, detail}) {
  return <div data-testid="channel-pair-detail"><p className="ui-state">{INTRO}</p><p className="ui-state">{pairDetail(state, detail)}</p></div>;
}

export function PairBody({state, token, detail, onPair, onRotate, copyState, onCopy, shown, onShow}) {
  return <div data-testid="channel-pair" data-pair-state={state}>
    <p className="ui-state" role="status" data-testid="channel-pair-words">{pairWords(state)}</p>
    <p>
      <button type="button" className="ui-btn" data-control="channel-pair" disabled={state === 'making'} onClick={onPair}>Pair the channel extension</button>
      {token ? <button type="button" className="ui-btn" data-control="channel-pair-rotate" onClick={onRotate}>Make a new token</button> : null}
    </p>
    {token ? <>
      <FactRows label="The token" rows={[{key: 'token', label: 'Token', value: shown ? token : '•'.repeat(16), tone: 'calm'}]} testId="channel-pair-token" />
      <p>
        <button type="button" className="ui-btn" data-control="channel-token-show" aria-pressed={shown} onClick={onShow}>{shown ? 'Hide' : 'Show'}</button>
        <button type="button" className="ui-btn" data-control="channel-token-copy" data-copy-state={copyState} onClick={onCopy}>
          {copyState === 'done' ? 'Copied' : copyState === 'manual' ? 'Copy failed: copy by hand' : 'Copy'}</button>
      </p>
    </> : null}
  </div>;
}

export function useChannelPair() {
  const make = usePairChannel();
  const [state, setState] = useState('idle');
  const [token, setToken] = useState('');
  const [detail, setDetail] = useState('');
  const [shown, setShown] = useState(false);
  const [copyState, setCopyState] = useState('idle');
  const timer = useRef(null);
  useEffect(() => {
    const onMessage = event => { if (isPairAnswer(event, window)) { clearTimeout(timer.current); setState('paired'); } };
    window.addEventListener('message', onMessage);
    return () => { window.removeEventListener('message', onMessage); clearTimeout(timer.current); };
  }, []);
  const run = rotate => {
    setState('making');
    setDetail('');
    make.mutate(rotate, {
      onSuccess: ({token: made}) => {
        setToken(made);
        const message = pairMessage(made, window.location.origin);
        if (!message) { setState('failed'); setDetail('the token has an unexpected shape'); return; }
        setState('waiting');
        window.postMessage(message, window.location.origin);   // to this page only; the extension's content script here listens
        clearTimeout(timer.current);
        timer.current = setTimeout(() => setState(s => (s === 'waiting' ? 'unanswered' : s)), ANSWER_WAIT_MS);
      },
      onError: error => { setState('failed'); setDetail(error?.message || ''); },
    });
  };
  const copy = () => copyPlainText(token).then(() => setCopyState('done'), () => setCopyState('manual'));
  return {state, token, detail, shown, copyState, onPair: () => run(false), onRotate: () => run(true), onCopy: copy, onShow: () => setShown(v => !v)};
}

/** The grid card of System > Settings. */
export function useChannelPairCard() {
  const pair = useChannelPair();
  return {id: CARD_ID, title: CARD_TITLE, urgency: 'info', calm: true, body: <PairBody {...pair} />, detail: <PairDetail state={pair.state} detail={pair.detail} />,
    help: 'Pairs the Chrome extension that reads the one Telegram channel you open, with this app. Owner only.'};
}
