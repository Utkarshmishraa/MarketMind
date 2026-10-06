// T-381: device approval for LAN / Tailscale access. A new device gets a random id cookie; it stays "pending"
// (pairing code shown on the device) until the owner approves it on the PC with an expiry. Approved devices
// then receive a signed token (lib/web-access.mjs) bound to this record. Node runtime only (route handlers,
// the gateway and the CLI scripts/web-access-devices.mjs); the middleware checks only the signed token.
//
// Store: /etc/mia/web-devices.json (owner mia, 0600): { version: 1, devices: [record] }
//   record = { id_hash, code, label, status: pending|approved|revoked, first_seen, last_seen, approved_at,
//              expires_at, user_agent, last_ip }
// The device id itself is never stored (only its SHA-256), so the file cannot be used to impersonate a device.
import { createHash, randomBytes } from 'node:crypto';
import { mkdtempSync, readFileSync, renameSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';

export const DEFAULT_DEVICES_FILE = '/etc/mia/web-devices.json';
export const MAX_PENDING = 20;
export const DEFAULT_APPROVAL_DAYS = 30;
export const MAX_APPROVAL_DAYS = 365;
export const UNKNOWN_IP = 'unknown (NAT)';
// 32 symbols without 0/O/1/I: a 6-character code is read out loud or typed on the PC.
const ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
const ID_PATTERN = /^[A-Za-z0-9_-]{20,24}$/;
const CODE_PATTERN = /^[A-Z2-9]{6}$/;

export function newDeviceId() { return randomBytes(16).toString('base64url'); }
export const isDeviceId = (value) => ID_PATTERN.test(String(value || ''));
export function hashDeviceId(id) { return createHash('sha256').update(String(id)).digest('hex'); }

/** 6-character pairing code derived from the id hash (30 bits; shown on the device, typed on the PC). */
export function pairingCode(idHash) {
  const digest = createHash('sha256').update(`pair:${idHash}`).digest();
  let code = '';
  for (let i = 0; i < 6; i++) code += ALPHABET[digest[i] % ALPHABET.length];
  return code;
}
export const formatCode = (code) => `${code.slice(0, 3)}-${code.slice(3)}`;
/** 'abc-def', 'ABC DEF' and 'abcdef' all mean ABCDEF; anything else is null. */
export function normalizeCode(text) {
  const code = String(text || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  return CODE_PATTERN.test(code) ? code : null;
}

/** Address to record per device. Loopback = the Windows port proxy hides the device (NAT); the WSL-VM fallback
 *  shows the Windows side of the WSL NAT, not the device either. Only a direct connection is the real address. */
export function clientAddressLabel(remote, { bind = '' } = {}) {
  const address = String(remote || '').replace(/^::ffff:/i, '').trim();
  if (!address || address === '127.0.0.1' || address === '::1' || address.startsWith('127.')) return UNKNOWN_IP;
  const b = String(bind || '').trim();
  if (b && address.split('.').slice(0, 3).join('.') === b.split('.').slice(0, 3).join('.')) return UNKNOWN_IP;
  return address;
}

export function emptyStore() { return { version: 1, devices: [] }; }

export function isApproved(record, now = Date.now()) {
  return !!record && record.status === 'approved' && Number.isFinite(Date.parse(record.expires_at)) && Date.parse(record.expires_at) > now;
}
export function effectiveStatus(record, now = Date.now()) {
  if (!record) return 'unknown';
  if (record.status === 'approved' && !isApproved(record, now)) return 'expired';
  return record.status;
}

const iso = (ms) => new Date(ms).toISOString();
const clip = (value, max) => String(value || '').replace(/[\r\n\t]/g, ' ').slice(0, max);

/** A device opened the pending page: upsert its record. Pending records are capped (oldest evicted). */
export function registerDevice(store, { idHash, userAgent = '', ip = UNKNOWN_IP, now = Date.now() }) {
  let record = store.devices.find((d) => d.id_hash === idHash);
  if (!record) {
    const pending = store.devices.filter((d) => d.status === 'pending').sort((a, b) => Date.parse(a.last_seen) - Date.parse(b.last_seen));
    while (pending.length >= MAX_PENDING) {
      const oldest = pending.shift();
      store.devices = store.devices.filter((d) => d !== oldest);
    }
    record = { id_hash: idHash, code: pairingCode(idHash), label: '', status: 'pending', first_seen: iso(now), last_seen: iso(now), approved_at: null, expires_at: null, user_agent: '', last_ip: UNKNOWN_IP };
    store.devices.push(record);
  }
  record.last_seen = iso(now);
  record.user_agent = clip(userAgent, 200);
  record.last_ip = clip(ip, 64) || UNKNOWN_IP;
  return record;
}

export function findByCode(store, code) {
  const wanted = normalizeCode(code);
  if (!wanted) throw new Error('A pairing code has 6 letters/digits (as shown on the device, e.g. ABC-DEF).');
  const matches = store.devices.filter((d) => d.code === wanted);
  if (matches.length === 0) throw new Error(`No device with code ${formatCode(wanted)}. Open the LAN address on the device first.`);
  if (matches.length > 1) throw new Error(`Code ${formatCode(wanted)} matches more than one device: revoke the old one first (device-revoke).`);
  return matches[0];
}

export function approveDevice(store, code, { days = DEFAULT_APPROVAL_DAYS, label = '', now = Date.now() } = {}) {
  const n = Number(days);
  if (!Number.isInteger(n) || n < 1 || n > MAX_APPROVAL_DAYS) throw new Error(`Approval lasts 1 to ${MAX_APPROVAL_DAYS} days (default ${DEFAULT_APPROVAL_DAYS}).`);
  const record = findByCode(store, code);
  record.status = 'approved';
  record.approved_at = iso(now);
  record.expires_at = iso(now + n * 24 * 3600 * 1000);
  if (label) record.label = clip(label, 60);
  return record;
}

export function revokeDevice(store, code, { now = Date.now() } = {}) {
  const record = findByCode(store, code);
  record.status = 'revoked';
  record.expires_at = iso(now);
  return record;
}

export function listDevices(store, now = Date.now()) {
  return [...store.devices]
    .sort((a, b) => Date.parse(b.last_seen) - Date.parse(a.last_seen))
    .map((d) => ({ ...d, status: effectiveStatus(d, now), code: formatCode(d.code) }));
}

// ---- file I/O (atomic replace, 0600) ----
export function loadStore(file = process.env.MIA_WEB_DEVICES_FILE || DEFAULT_DEVICES_FILE) {
  try {
    const data = JSON.parse(readFileSync(file, 'utf8'));
    return data && Array.isArray(data.devices) ? { version: 1, devices: data.devices } : emptyStore();
  } catch {
    return emptyStore();
  }
}

export function saveStore(store, file = process.env.MIA_WEB_DEVICES_FILE || DEFAULT_DEVICES_FILE) {
  const dir = path.dirname(file);
  const tmpDir = mkdtempSync(path.join(dir, '.web-devices.'));
  const tmp = path.join(tmpDir, 'web-devices.json');
  writeFileSync(tmp, `${JSON.stringify({ version: 1, updated: new Date().toISOString(), devices: store.devices }, null, 2)}\n`, { mode: 0o600 });
  renameSync(tmp, file);
  try { require('node:fs').rmdirSync(tmpDir); } catch { /* best effort */ }
}

/** Read-modify-write under one call; returns what `fn` returns. */
export function withStore(fn, file = process.env.MIA_WEB_DEVICES_FILE || DEFAULT_DEVICES_FILE) {
  const store = loadStore(file);
  const result = fn(store);
  saveStore(store, file);
  return result;
}

/**
 * Gateway-side check (no secret needed): the store is authoritative. A device whose record is missing, pending,
 * expired or revoked loses its approval cookie; a revoked device also loses its session. Re-reads the file when
 * its mtime changes, at most every `ttlMs`.
 */
export function createDeviceGuard({ file = process.env.MIA_WEB_DEVICES_FILE || DEFAULT_DEVICES_FILE, now = () => Date.now(), ttlMs = 5000 } = {}) {
  let store = emptyStore(); let mtime = -1; let checked = -Infinity;
  function refresh() {
    const t = now();
    if (t - checked < ttlMs) return;
    checked = t;
    let m = 0;
    try { m = statSync(file).mtimeMs; } catch { m = 0; }
    if (m !== mtime) { mtime = m; store = loadStore(file); }
  }
  /** idHash: from the device id cookie (hashed by the caller); tokenHash: `d` of the signed token payload. */
  function verdict({ idHash = '', tokenHash = '' }) {
    refresh();
    const t = now();
    const record = store.devices.find((d) => d.id_hash === (tokenHash || idHash)) || null;
    const approved = isApproved(record, t) && (!idHash || !tokenHash || idHash === tokenHash);
    return { stripDevice: !!tokenHash && !approved, stripSession: !!record && record.status === 'revoked' };
  }
  return { verdict, refresh: () => { checked = -Infinity; refresh(); } };
}
