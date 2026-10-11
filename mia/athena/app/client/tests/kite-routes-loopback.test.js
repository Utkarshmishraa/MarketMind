// T-477/T-675: Kite routes use the shared Athena backend resolver, retaining localhost defaults while supporting
// service-name overrides when the client runs in Docker.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const dir = path.join(__dirname, '..', 'app', 'api', 'broker', 'kite');

describe('Kite broker routes use the configured Athena backend', () => {
  for (const name of ['connect', 'status', 'disconnect', 'diagnostics']) {
    it(name, () => {
      const src = fs.readFileSync(path.join(dir, name, 'route.js'), 'utf8');
      expect(src).not.toMatch(/localhost/);
      expect(src).toMatch(/serverBackend\('athena'\)/);
    });
  }
});
