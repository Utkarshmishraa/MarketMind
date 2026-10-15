import {clampAge, timestampAge} from '@/lib/ist-format';
// T-394.3 global critical banner: pure model (unit-tested in tests/global-alerts.test.jsx). Everything here is derived from
// the Orchestrator /monitor payload (the same JSON and the same rules as the desk's alerts-fx.js) and stores nothing secret.
import fx from './fx';

export const MONITOR_PATH = '/api/orchestrator/monitor?mode=live';
export const ACKS_PATH = '/api/orchestrator/alerts/acks';
export const ACK_PATH = '/api/orchestrator/alerts/ack';
export const DAY_POLICY_PATH = '/api/orchestrator/desk/day-policy';
export const ALERTS_POLL_MS = 15000;
export const FIRED_KEY = 'mm-alert-fired';   // ids an owner tab (or the desk) already handled, per IST day, same origin
export const ACKED_KEY = 'mm-alert-acked';   // ids acknowledged in this browser, per IST day (server acks are read too)
export const PREFS_KEY = 'mia-fx-prefs';     // the desk's own mute / volume key (shared with /orchestrator-ui on this origin)
// The shell plays the desk's three sound families only (siren = stop / money at risk, coins = exit as planned, chime = idea).
export const SHELL_SOUNDS = Object.freeze(['siren', 'coins']);

const num = (v) => (v === null || v === undefined || v === '' ? NaN : Number(v));
const str = (v) => (v === null || v === undefined ? '' : String(v));

/** CRITICAL for the global banner: a critical desk event, or a stop approaching on a held trade (alerts-fx rules). */
export const isBannerEffect = (e) => Boolean(e) && e.visual !== 'none' && (e.severity === 'critical' || e.event === 'STOP_APPROACHING');

// 9 Oct 2026 (user: louder): default volume 100 % (alerts-fx loud.default_volume); a saved volume equal to the old default
// (0.7, never moved) counts as the new default, exactly as the desk reads it.
export function readPrefs(storage, defaults = (fx.CONFIG.loud && fx.CONFIG.loud.default_volume) || fx.CONFIG.sound.default_volume) {
  let p = null;
  try { p = JSON.parse(storage?.getItem(PREFS_KEY) || 'null'); } catch { p = null; }
  const old = p && p.v !== 2 && Number(p.volume) === Number(fx.CONFIG.sound.default_volume);
  const volume = !old && Number.isFinite(Number(p?.volume)) ? Math.min(1, Math.max(0, Number(p.volume))) : defaults;
  return {muted: p?.muted === true, volume};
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
  return {fired, acked, quiet, flood, reduced: false, muted: Boolean(prefs?.muted) || !(Number(prefs?.volume) > 0), soundReady: Boolean(soundReady)};
}

/** alerts-fx classify + plan for one payload. */
export function evaluate({monitor, now, fired = new Set(), acked = () => false, prefs = {muted: false, volume: 0.7}, soundReady = true}) {
  if (!monitor) return {effects: [], ctx: null};
  const ctx = fxContext({monitor, now, fired, acked, prefs, soundReady});
  const effects = fx.plan(fx.classify({now, alerts: monitor.alerts || [], active: monitor.active || [], day: fx.istDayOf(now)}), ctx);
  return {effects, ctx};
}

/** Banner items (most severe first) with the contract, the stop and the LTP of the held position when the payload has them. */
export function bannerItems(effects, monitor, now) {
  const rows = new Map((monitor?.active || []).map((r) => [str(r.position_id || r.key), r]));
  const at = new Map((monitor?.alerts || []).map((a) => [str(a.event_id), Date.parse(a.event_at)]));
  return (effects || []).filter(isBannerEffect).map((e) => {
    const row = rows.get(str(e.positionId)) || null;
    const t = at.get(e.id);
    return {
      id: e.id, event: e.event, severity: e.severity, source: e.source, label: e.label, text: e.text,
      contract: str(e.tradingsymbol || row?.tradingsymbol || e.symbol), symbol: e.symbol,
      stop: num(row?.current_stop ?? row?.stop), ltp: num(row?.ltp),
      ...(timestampAge(t, now).title ? {ageTitle: timestampAge(t, now).title} : {}),
      ageS: Number.isFinite(t) ? clampAge(Math.round((now - t) / 1000)) : null,
    };
  });
}

const price = (v) => (Number.isFinite(v) ? v.toFixed(2) : null);
export function ageLabel(s) {
  if (!Number.isFinite(s)) return null;
  s = clampAge(s);
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  return m < 120 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** "contract · rule stop 184.00 reached · LTP 182.40 · 3 s · your decision" (design §5). */
export function bannerLine(item) {
  const stop = price(item.stop);
  const what = item.event === 'STOP_HIT' && stop ? `rule stop ${stop} reached`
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
  tier: item.severity === 'critical' ? 'critical' : 'action', source: 'athena-shell'});

/** The sounds the owner tab plays for this evaluation: new effects with a siren / coins sound (alerts-fx decided mute etc.). */
export const soundsToPlay = (effects) => (effects || []).filter((e) => e.isNew && e.sound && SHELL_SOUNDS.includes(e.sound));
