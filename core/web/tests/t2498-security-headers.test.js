// T-2498 (security audit 31 Oct): every answer of the web app carries the browser protections, and Next's image
// optimizer endpoint is off (no page uses next/image; Next 14's optimizer has unauthenticated RCE / DoS advisories).
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import nextConfig from '../next.config.js';

const WEB = path.resolve(__dirname, '..');

function sources(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) return entry.name === 'node_modules' || entry.name.startsWith('.') ? [] : sources(full);
    return /\.(jsx?|tsx?|mjs|cjs)$/.test(entry.name) ? [full] : [];
  });
}

describe('the web app security headers', () => {
  it('sends framing, plugin, base, form, sniffing, referrer and device-permission protections on every path', async () => {
    const rules = await nextConfig.headers();
    const every = rules.find((rule) => rule.source === '/:path*');
    const headers = Object.fromEntries(every.headers.map(({ key, value }) => [key.toLowerCase(), value]));
    const csp = headers['content-security-policy'].split(';').map((part) => part.trim());
    expect(csp).toEqual(expect.arrayContaining(["frame-ancestors 'self'", "object-src 'none'", "base-uri 'self'", "form-action 'self'"]));
    expect(headers['x-frame-options']).toBe('SAMEORIGIN');
    expect(headers['x-content-type-options']).toBe('nosniff');
    expect(headers['referrer-policy']).toBe('same-origin');
    expect(headers['permissions-policy']).toMatch(/camera=\(\)/);
    expect(headers['permissions-policy']).toMatch(/microphone=\(\)/);
    expect(headers['permissions-policy']).not.toMatch(/clipboard/);   // Copy buttons keep working
  });

  it('keeps the image optimizer endpoint off while no page uses next/image', () => {
    expect(nextConfig.images.unoptimized).toBe(true);
    expect(nextConfig.images.remotePatterns).toEqual([]);
    const users = ['app', 'components', 'lib', 'hooks'].flatMap((dir) => sources(path.join(WEB, dir)))
      .filter((file) => /from ['"]next\/image['"]/.test(readFileSync(file, 'utf8')));
    expect(users).toEqual([]);
  });
});
