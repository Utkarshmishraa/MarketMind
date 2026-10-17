'use client';

// 6 Oct (layered header, layer 2): the one status strip under the navigation. It shows, once for every page:
// the page name, the market session, the Kite connection, the data source, the read-only notice, the ONE clock
// (IST) and the ONE refresh control ("refreshed 15 s ago"). Pages do not repeat any of these.
// Read-only: every value here is a GET; the refresh button only re-reads data (window event 'mia-refresh').
import {useCallback, useEffect, useState} from 'react';
import {backendFetch, getKiteConnection} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {fetchDataSources, providerLabel} from '@/lib/data-sources';
import {istHeaderClock, refreshedAgo, timestampAge} from '@/lib/ist-format';
import {MIA_REFRESHED_EVENT, requestRefresh, useMiaRefresh} from '@/lib/mia-refresh';
import {marketSession, sessionWord} from '@/lib/trading-window';
import {fetchShellContext} from '@/lib/use-shell-status';
import Icon from './ui/Icon';

const POLL_MS = 60000;
const SESSION_TONE = {LIVE: 'good', PRE_OPEN: 'warn', CLOSING: 'warn', UNKNOWN: 'warn', HOLIDAY: 'neutral', CLOSED: 'neutral'};
const SESSION_LABEL = {LIVE: 'Market open', PRE_OPEN: 'Pre-open', CLOSING: 'Closing', UNKNOWN: 'Session ?', HOLIDAY: 'Holiday', CLOSED: 'Market closed'};

// Fallback when the Orchestrator's exchange calendar cannot be read: the session schedule and holiday calendar this
// server sends (GET /api/shell/context), by the one client session check (lib/trading-window marketSession). T-913: it
// was a weekday clock with 09:15-15:30 literals, so it named the wrong close (F&O trades to 15:40 since 3 Aug 2026)
// and called a holiday "Session hours". No schedule = "Session ?", never a guess.
export function clockSession(config, now = Date.now()) {
  return sessionWord(marketSession(config, now));
}

async function getSessionMode() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 4000);
  try {
    const response = await backendFetch(`${orchestratorBaseUrl()}/api/orchestrator/session/mode`, {cache: 'no-store', signal: controller.signal});
    if (!response.ok) return null;
    const body = await response.json();
    return body && typeof body.mode === 'string' ? body : null;
  } catch { return null; } finally { clearTimeout(timer); }
}

/** One short chip text for the data sources: "Data: Kite", or the mix when families differ. */
export function dataSourceChip(payload) {
  const selection = payload && typeof payload === 'object' ? payload.selection || {} : {};
  const names = [...new Set(Object.values(selection).filter(Boolean))];
  if (!names.length) return null;
  const label = names.map((n) => `${providerLabel(n).tone === 'remote' ? 'REMOTE ' : ''}${providerLabel(n).short}`).join(' + ');
  const detail = Object.entries(selection).map(([family, name]) => `${family.replace(/_/g, ' ')}: ${providerLabel(name).long}`).join(' · ');
  return {label: `Data: ${label}`, detail, remote: names.some((n) => providerLabel(n).tone === 'remote')};
}

export default function HeaderStatus({pageName, inNav = false}) {
  const [now, setNow] = useState(null);           // null until mounted: no server/client clock mismatch
  const [session, setSession] = useState(null);   // {mode,label,...} from the exchange calendar, or null
  const [kite, setKite] = useState(undefined);    // undefined = checking, null = unreadable, {connected}
  const [sources, setSources] = useState(null);
  const [stamp, setStamp] = useState(null);
  const [busy, setBusy] = useState(false);
  const [context, setContext] = useState(null);   // the session schedule + calendar (fallback only), or null

  const load = useCallback(async () => {
    const [mode, connection, data, ctx] = await Promise.all([
      getSessionMode(), getKiteConnection(), fetchDataSources().catch(() => null), fetchShellContext().catch(() => null),
    ]);
    setSession(mode); setKite(connection); setSources(dataSourceChip(data)); setContext(ctx);
  }, []);

  useEffect(() => {
    setNow(Date.now()); setStamp(Date.now());
    load();
    const tick = setInterval(() => setNow(Date.now()), 5000);
    const poll = setInterval(load, POLL_MS);
    const onRefreshed = (event) => setStamp(Number(event?.detail?.at) || Date.now());
    window.addEventListener(MIA_REFRESHED_EVENT, onRefreshed);
    return () => { clearInterval(tick); clearInterval(poll); window.removeEventListener(MIA_REFRESHED_EVENT, onRefreshed); };
  }, [load]);

  useMiaRefresh(async () => {
    setBusy(true); setStamp(Date.now());
    try { await load(); } finally { setBusy(false); }
  });

  const sessionText = session ? (SESSION_LABEL[session.mode] || session.label) : now ? clockSession(context, now) : '';
  const sessionTitle = session
    ? `${session.label}${session.calendar_verified === false ? ' · exchange calendar not verified for today' : ''} (Orchestrator exchange calendar)`
    : context?.schedule
      ? 'From the session schedule and holiday calendar (config/session_schedule.yaml, market_calendar.json): the Orchestrator exchange calendar is unreachable'
      : 'Session unknown: the Orchestrator exchange calendar and the session schedule are both unreadable';
  const clock = now ? istHeaderClock(now).split(' · ') : [''];
  const kiteText = kite === undefined ? 'Kite …' : kite === null ? 'Kite ?' : kite.connected ? 'Kite connected' : 'Kite login needed';
  const kiteTone = kite === undefined || kite === null ? 'warn' : kite.connected ? 'good' : 'bad';

  return (
    <div className="statusbar" role="region" aria-label="Status">
      {/* T-385: data-in-nav lets globals.css hide this copy while the top bar shows the same name as its active link. */}
      {pageName ? <span className="statusbar-page" data-in-nav={inNav ? 'true' : undefined} aria-hidden="true">{pageName}</span> : null}
      <div className="statusbar-chips">
        {sessionText ? <span className="statusbar-chip" data-chip="session" data-tone={session ? SESSION_TONE[session.mode] || 'neutral' : 'neutral'} title={sessionTitle}>{sessionText}</span> : null}
        <span className="statusbar-chip" data-chip="kite" data-tone={kiteTone} title="Zerodha Kite session for live market data (read-only; no orders)">{kiteText}</span>
        {sources ? <span className="statusbar-chip" data-chip="data" data-tone={sources.remote ? 'warn' : 'neutral'} title={sources.detail}>{sources.label}</span> : null}
        <span className="statusbar-chip" data-chip="mode" title="Read-only: MIA never places, modifies or cancels orders">Read-only · No live orders</span>
      </div>
      <div className="statusbar-side">
        <time className="statusbar-clock" data-chip="clock" title="Indian Standard Time" dateTime={now ? new Date(now).toISOString() : undefined}>
          {clock[0]}{clock[1] ? <span className="statusbar-date"> · {clock[1]}</span> : null}{now ? <span className="statusbar-tz"> IST</span> : null}
        </time>
        <button type="button" className="statusbar-refresh" onClick={() => requestRefresh('header')} disabled={busy}
          aria-label="Refresh this page's data (read-only)" title={timestampAge(stamp, now).title || "Re-read the data on this page and the status above. Read-only: nothing is changed."}>
          <span className={busy ? 'statusbar-spin' : undefined}><Icon name="refresh" size={14} /></span>
          <span className="statusbar-ago">{now && stamp ? refreshedAgo(stamp, now) : 'Refresh'}</span>
        </button>
      </div>
    </div>
  );
}
