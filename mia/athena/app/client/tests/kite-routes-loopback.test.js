// T-477 (UD-2): the Kite broker routes reach Athena on the loopback address, never through a 'localhost' name lookup
// (which can resolve to ::1 or be shadowed); AI_SERVICE_URL still overrides.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const dir = path.join(__dirname, '..', 'app', 'api', 'broker', 'kite');

describe('Kite broker routes default to 127.0.0.1', () => {
  for (const name of ['connect', 'status', 'disconnect', 'diagnostics']) {
    it(name, () => {
      const src = fs.readFileSync(path.join(dir, name, 'route.js'), 'utf8');
      expect(src).not.toMatch(/localhost/);
      expect(src).toMatch(/process\.env\.AI_SERVICE_URL \|\| 'http:\/\/127\.0\.0\.1:8000'/);
    });
  }
});
