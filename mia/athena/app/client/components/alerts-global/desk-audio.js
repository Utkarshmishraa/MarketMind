/**
 * T-803 RECURRING: a framed Desk's request to this shell's audio, or null. {kind: 'state'} for {mm: 'shell-audio?'};
 * {kind: 'play', name, volume, times} for {mm: 'shell-play'} with a known tone, volume 0..1 and 1-3 plays. Only from a
 * child frame (never this window) of an allowed origin. Pure.
 */
export function deskAudioRequest(ev, win, allowed, tones) {
  const d = ev && ev.data;
  if (!d || d.v !== 1 || !ev.source || ev.source === win || !allowed || !allowed.has(ev.origin)) return null;
  if (d.mm === 'shell-audio?') return {kind: 'state'};
  if (d.mm !== 'shell-play' || typeof d.name !== 'string' || !tones || !Object.prototype.hasOwnProperty.call(tones, d.name)) return null;
  const volume = Number(d.volume), times = Math.floor(Number(d.times) || 1);
  if (!Number.isFinite(volume)) return null;
  return {kind: 'play', name: d.name, volume: Math.max(0, Math.min(1, volume)), times: Math.max(1, Math.min(3, times))};
}
