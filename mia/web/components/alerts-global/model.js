import {ageLabel as sharedAgeLabel, clampAge, timestampAge} from '@/lib/ist-format';
// T-394.3 global critical banner: pure model (unit-tested in tests/global-alerts.test.jsx). Everything here is derived from
// the Orchestrator /monitor payload. T-1181: every alert RULE (classify, plan, banner, sound, mute) lives in the Desk's
// alerts-fx.js, imported through ./fx; this file only adapts its output to the shell banner and stores nothing secret.
import fx from './fx';

export const MONITOR_PATH = '/api/orchestrator/monitor?mode=live&view=alerts';
// T-1269: the Dashboard's full monitor read (its own React Query key). Both /monitor URLs live in this one module, the
// owner of GET /monitor in the web app (docs/architecture/owners.yaml monitor_poll).
export const DASHBOARD_MONITOR_PATH = '/api/orchestrator/monitor?mode=live';
// T-1510: the Desk's own list read (desk-v2.js polls the same URL), so the Charts list is the Desk's list
export const DESK_MONITOR_PATH = '/api/orchestrator/monitor?mode=live&view=desk';
export const ACKS_PATH = '/api/orchestrator/alerts/acks';
export const ACK_PATH = '/api/orchestrator/alerts/ack';
export const DAY_POLICY_PATH = '/api/orchestrator/desk/day-policy';
export const ALERTS_POLL_MS = 15000;
export const FIRED_KEY = 'mm-alert-fired';   // ids an owner tab (or the desk) already handled, per IST day, same origin
export const ACKED_KEY = 'mm-alert-acked';   // ids acknowledged in this browser, per IST day (server acks are read too)
export const PREFS_KEY = fx.PREFS_KEY;       // T-909: the one sound on / off (shared with /orchestrator-ui on this origin)
// The shell plays the desk's three sound families only (siren = stop / money at risk, coins = exit as planned, chime = idea).
export const SHELL_SOUNDS = Object.freeze(['siren', 'coins']);

/** Read the compact shell contract; a 304 reuses the last payload without advancing its observed time. */
export async function readAlertsView(fetcher, url, etag) {
  const headers = {Accept: 'application/json'};
  if (etag) headers['If-None-Match'] = etag;
  const response = await fetcher(url, {cache: 'no-store', headers});
  const nextEtag = response.headers?.get?.('ETag') || etag || null;
  if (response.status === 304) return {unchanged: true, data: null, etag: nextEtag};
  if (!response.ok) throw new Error(`Monitor answered HTTP ${response.status}`);
  const data = await response.json();
  if (!data || data.view !== 'alerts') throw new Error('Monitor answered an unknown alerts view');
  return {unchanged: false, data, etag: nextEtag};
}

const num = (v) => (v === null || v === undefined || v === '' ? NaN : Number(v));
const str = (v) => (v === null || v === undefined ? '' : String(v));

/** CRITICAL for the global banner: the rule lives in alerts-fx.js (T-1181: no copy here). */
export const isBannerEffect = fx.isBannerEffect;

// T-909 (owner 17 Oct): sound on / off only, read and written exactly as the desk does (alerts-fx readSoundPrefs): an old
// saved volume is ignored, an old mute is honoured. Sounds play at full level; the system volume decides loudness.
export function readPrefs(storage) {
  let raw = null;
  try { raw = storage?.getItem(PREFS_KEY) ?? null; } catch { raw = null; }
  return fx.readSoundPrefs(raw);
}
export function writePrefs(storage, muted) {
  try { storage?.setItem(PREFS_KEY, fx.soundPrefsValue(muted)); } catch { /* preference store blocked */ }
}

/** A per-day id set from storage (an earlier day's set is empty). */
export function readDaySet(storage, key, day) {
  try {
    const v = JSON.parse(storage?.getItem(key) || 'null');
    return new Set(v && v.day === day && Array.isArray(v.ids) ? v.ids.map(String) : []);
  } catch { return new Set(); }
}
export function writeDaySet(storage, key, day, set) {
  try { storage?.setItem(key, JSON.stringify({day, ids: [...set].slice(-500)})); } catch { /* preference store blocked */ }
}

/** The alerts-fx context for a payload (quiet window and flood mode come from the server's alerts_policy). */
export function fxContext({monitor, now, fired, acked, prefs, soundReady}) {
  const policy = monitor?.alerts_policy?.enabled ? monitor.alerts_policy : null;
  const quiet = Boolean(policy && policy.quiet_from && policy.quiet_until && now >= Date.parse(policy.quiet_from) && now < Date.parse(policy.quiet_until));
  const flood = Boolean(policy && monitor?.alert_stats?.flood);
  return {fired, acked, quiet, flood, reduced: false, muted: Boolean(prefs?.muted), soundReady: Boolean(soundReady)};
}

/** alerts-fx classify + plan for one payload. */
export function evaluate({monitor, now, fired = new Set(), acked = () => false, prefs = {muted: false}, soundReady = true}) {
  if (!monitor) return {effects: [], ctx: null};
  const ctx = fxContext({monitor, now, fired, acked, prefs, soundReady});
  // T-911: the Desk checks come from the one alert service (monitor.alerts_derived), with the ids the desk uses
  const effects = fx.plan(fx.classify({now, alerts: monitor.alerts || [], active: monitor.active || [], day: fx.istDayOf(now), derived: monitor.alerts_derived}), ctx);
  return {effects, ctx};
}

/** T-1181: the CRITICAL-tier alert ids of a /monitor payload (the Dashboard's count looks their acknowledgements up). */
export const criticalAlertKeys = (monitor) => (monitor?.alerts || [])
  .filter((a) => String(a?.tier || '').toLowerCase() === 'critical' && a.event_id).map((a) => String(a.event_id));

/** Banner items (most severe first) with the contract, the stop and the LTP of the held position when the payload has them. */
export function bannerItems(effects, monitor, now) {
  const rows = new Map((monitor?.active || []).map((r) => [str(r.position_id || r.key), r]));
  const at = new Map((monitor?.alerts || []).map((a) => [str(a.alert_key || a.event_id), Date.parse(a.event_at)]));   // T-911: effect ids are alert keys
  return (effects || []).filter(isBannerEffect).map((e) => {
    const row = rows.get(str(e.positionId)) || null;
    const t = at.get(e.id);
    return {
      id: e.id, event: e.event, severity: e.severity, source: e.source, label: e.label, text: e.text,
      // T-1115: alerts-fx sets a STOP_HIT's detail only after a trail ("Trailing stop reached: … · Trail history: …")
      ...(e.event === 'STOP_HIT' && e.detail ? {trail: e.detail} : {}),
      contract: str(e.tradingsymbol || row?.tradingsymbol || e.symbol), symbol: e.symbol,
      stop: num(row?.current_stop ?? row?.stop), ltp: num(row?.ltp),
      ...(timestampAge(t, now).title ? {ageTitle: timestampAge(t, now).title} : {}),
      ageS: Number.isFinite(t) ? clampAge(Math.round((now - t) / 1000)) : null,
    };
  });
}

const price = (v) => (Number.isFinite(v) ? v.toFixed(2) : null);
export const ageLabel = (seconds, now = Date.now()) => Number.isFinite(seconds) ? sharedAgeLabel(seconds, now) : null;

/** "contract · rule stop 184.00 reached · LTP 182.40 · 3 s · your decision" (design §5). */
export function bannerLine(item) {
  const stop = price(item.stop);
  const what = item.event === 'STOP_HIT' && item.trail ? item.trail
    : item.event === 'STOP_HIT' && stop ? `rule stop ${stop} reached`
    : item.event === 'STOP_APPROACHING' && stop ? `stop ${stop} approaching` : item.label;
  return [item.contract, what, price(item.ltp) ? `LTP ${price(item.ltp)}` : null, ageLabel(item.ageS), 'your decision']
    .filter(Boolean).join(' · ');
}

/** Acknowledge = seen. Offered only when the server said this session may write (not read-only, flag known). */
export const canAcknowledge = (readOnly) => readOnly === false;

/** The items left after acknowledging (local and server acknowledgements). */
export const unacked = (items, isAcked) => (items || []).filter((i) => !isAcked(i.id));

/** The body of POST /alerts/ack for one banner item (the desk's alerts-fx sends the same fields). */
export const ackBody = (item) => ({key: item.id, symbol: item.symbol || '', kind: item.event,
  tier: item.severity === 'critical' ? 'critical' : 'action', source: 'web-shell'});

/** The sounds the owner tab plays for this evaluation: new effects with a siren / coins sound (alerts-fx decided mute etc.). */
export const soundsToPlay = (effects) => (effects || []).filter((e) => e.isNew && e.sound && SHELL_SOUNDS.includes(e.sound));
