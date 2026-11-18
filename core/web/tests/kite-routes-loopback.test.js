// The broker feature service owns backend selection; transport routes stay thin.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const dir = path.join(__dirname, '..', 'app', 'api', 'kite');   // T-2508 R2: outside the /api/broker proxy
const service = path.join(__dirname, '..', 'lib', 'server', 'broker', 'broker-service.server.ts');

describe('Kite broker routes delegate to the configured broker feature service', () => {
  // Every Kite route that exists (T-1207 deleted the unreachable connect / status / disconnect / diagnostics routes).
  const routes = fs.readdirSync(dir).filter((n) => fs.existsSync(path.join(dir, n, 'route.js'))).sort();
  it('the kept routes are credentials and login', () => {
    expect(routes).toEqual(['credentials', 'login']);
  });
  for (const name of routes) {
    it(name, () => {
      const src = fs.readFileSync(path.join(dir, name, 'route.js'), 'utf8');
      expect(src).not.toMatch(/localhost/);
      expect(src).toMatch(/brokerController\./);
      expect(src).not.toMatch(/\bfetch\s*\(/);
    });
  }

  it('resolves the broker upstream in the server-side service', () => {
    expect(fs.readFileSync(service, 'utf8')).toMatch(/serverBackend\('broker'\)/);
  });
});
