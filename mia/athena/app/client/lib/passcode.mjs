// T-231: phone-access passcode. Only a salted scrypt hash is stored (/etc/mia/web-access.json, owner mia, 0600);
// the passcode itself is never written, logged or returned. Node runtime only (route handler, CLI).
import { randomBytes, scrypt, timingSafeEqual } from 'node:crypto';
import { readFile } from 'node:fs/promises';

export const DEFAULT_PASSCODE_FILE = '/etc/mia/web-access.json';
export const MIN_PASSCODE_LENGTH = 6;
export const MAX_PASSCODE_LENGTH = 128;
const PARAMS = { N: 32768, r: 8, p: 1, keylen: 32 };
const MAXMEM = 128 * 1024 * 1024;

function derive(passcode, salt, { N, r, p, keylen }) {
  return new Promise((resolve, reject) => {
    scrypt(String(passcode).normalize('NFC'), salt, keylen, { N, r, p, maxmem: MAXMEM }, (err, key) => (err ? reject(err) : resolve(key)));
  });
}

export function passcodeProblem(passcode) {
  const text = String(passcode ?? '');
  if (text.length < MIN_PASSCODE_LENGTH) return `The passcode must have at least ${MIN_PASSCODE_LENGTH} characters.`;
  if (text.length > MAX_PASSCODE_LENGTH) return `The passcode must have at most ${MAX_PASSCODE_LENGTH} characters.`;
  if (/[\r\n]/.test(text)) return 'The passcode must be a single line.';
  return null;
}

export async function hashPasscode(passcode, { params = PARAMS, now = new Date() } = {}) {
  const problem = passcodeProblem(passcode);
  if (problem) throw new Error(problem);
  const salt = randomBytes(16);
  const hash = await derive(passcode, salt, params);
  return { version: 1, algorithm: 'scrypt', ...params, salt: salt.toString('base64'), hash: hash.toString('base64'), updated_at: now.toISOString() };
}

export async function verifyPasscode(passcode, record) {
  try {
    if (!record || record.algorithm !== 'scrypt' || typeof passcode !== 'string' || passcode.length > MAX_PASSCODE_LENGTH) return false;
    const expected = Buffer.from(String(record.hash), 'base64');
    const params = { N: Number(record.N), r: Number(record.r), p: Number(record.p), keylen: expected.length };
    if (!expected.length || ![params.N, params.r, params.p].every(Number.isInteger)) return false;
    const actual = await derive(passcode, Buffer.from(String(record.salt), 'base64'), params);
    return actual.length === expected.length && timingSafeEqual(actual, expected);
  } catch {
    return false;
  }
}

export async function readPasscodeRecord(file = process.env.MIA_WEB_ACCESS_FILE || DEFAULT_PASSCODE_FILE) {
  try {
    return JSON.parse(await readFile(file, 'utf8'));
  } catch {
    return null;
  }
}

/**
 * Failed-login limiter. Every LAN connection arrives from 127.0.0.1 (Windows port proxy), so the limit is
 * global: after `max` failures inside `windowMs` further attempts are refused until the oldest failure ages
 * out. The PC (loopback) never needs a login, so a lock-out cannot lock the owner out of MIA.
 */
export function createLoginLimiter({ max = 5, windowMs = 15 * 60 * 1000 } = {}) {
  let failures = [];
  const prune = (now) => { failures = failures.filter(t => now - t < windowMs); };
  return {
    retryAfterSeconds(now = Date.now()) {
      prune(now);
      return failures.length >= max ? Math.max(1, Math.ceil((failures[0] + windowMs - now) / 1000)) : 0;
    },
    fail(now = Date.now()) { prune(now); failures.push(now); },
    reset() { failures = []; },
  };
}
