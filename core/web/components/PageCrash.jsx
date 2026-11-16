'use client';
// T-3133: the one crash card of app/error.jsx (inside the shell: header, alerts and sound keep running) and
// app/global-error.jsx (the shell itself failed). Colours carry fallbacks: on a root crash the app's stylesheets may be gone.
import {useEffect, useState} from 'react';
import {boundaryOpened, isChunkError, reloadOnce, reportCrash} from '@/lib/page-crash';

const WORDS = {
  reloading: {title: 'Loading the new version of this page', line: 'Part of this page could not be fetched, usually because a new version went live. Reloading it now.'},
  chunk: {title: 'This page could not load', line: 'Part of it could not be fetched, even after one reload. Check the connection, then reload.'},
  page: {title: 'This page stopped working', line: 'Something went wrong while drawing it. Try again, or reload the page.'},
  root: {title: 'MarketMind stopped working on this tab', line: 'Alerts and sound are stopped on this tab until it works again. Try again, or reload the tab.'},
};
const KEEPS_RUNNING = 'The header, alerts and sound keep running.';
const NOTED = 'What failed has been noted for checking.';

export default function PageCrash({error, reset, where = 'page'}) {
  const chunk = isChunkError(error);
  const [refused, setRefused] = useState(false);   // the one reload was already used (or cannot be guarded)
  useEffect(() => {
    const close = boundaryOpened();
    reportCrash(error, where);
    setRefused(chunk && !reloadOnce());
    return close;
  }, [error, where, chunk]);

  const reloading = chunk && !refused;
  const words = WORDS[reloading ? 'reloading' : chunk ? 'chunk' : where];
  return (
    <section role="alert" data-testid="page-crash" data-state={reloading ? 'reloading' : 'card'} style={{
      display: 'grid', gap: 10, margin: 16, padding: 20, maxWidth: 560, borderRadius: 8,
      border: '1px solid var(--critL, currentColor)', background: 'var(--critBg, transparent)', color: 'var(--text, inherit)',
    }}>
      <strong style={{fontSize: 'var(--f20)'}}>{words.title}</strong>
      <div>{words.line}</div>
      {reloading ? null : <div style={{color: 'var(--muted, inherit)', fontSize: 'var(--f12)'}}>{where === 'page' ? `${KEEPS_RUNNING} ` : ''}{NOTED}</div>}
      <div style={{display: 'flex', flexWrap: 'wrap', gap: 8}}>
        {reloading ? null : <button type="button" className="ui-btn" data-testid="crash-try-again" onClick={() => reset?.()}>Try again</button>}
        <button type="button" className="ui-btn" data-testid="crash-reload" onClick={() => window.location.reload()}>Reload</button>
      </div>
    </section>
  );
}
