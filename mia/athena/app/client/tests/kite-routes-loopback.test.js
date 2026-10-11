// The broker feature service owns backend selection; transport routes stay thin.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const dir = path.join(__dirname, '..', 'app', 'api', 'broker', 'kite');
const service = path.join(__dirname, '..', 'lib', 'server', 'broker', 'broker-service.server.js');

describe('Kite broker routes delegate to the configured broker feature service', () => {
  for (const name of ['connect', 'status', 'disconnect', 'diagnostics']) {
    it(name, () => {
      const src = fs.readFileSync(path.join(dir, name, 'route.js'), 'utf8');
      expect(src).not.toMatch(/localhost/);
      expect(src).toMatch(/brokerController\./);
      expect(src).not.toMatch(/\bfetch\s*\(/);
    });
  }

  it('resolves the Athena upstream in the server-side service', () => {
    expect(fs.readFileSync(service, 'utf8')).toMatch(/serverBackend\('athena'\)/);
  });
});
