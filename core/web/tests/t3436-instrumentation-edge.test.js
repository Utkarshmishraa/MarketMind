// T-3436 (13 Nov: deploy 469e54ede failed, the edge build pulled node:crypto / node:fs): the server-error import must sit
// inside the NEXT_RUNTIME === 'nodejs' branch so the edge bundle drops it as dead code. Fails on the old early-return
// form. Behaviour: the hook imports and reports only on the Node runtime.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

const SRC = readFileSync(fileURLToPath(new URL('../instrumentation.js', import.meta.url)), 'utf8');

describe('T-3436 instrumentation stays out of the edge bundle', () => {
  afterEach(() => { delete process.env.NEXT_RUNTIME; vi.restoreAllMocks(); });

  it('the dynamic import is guarded by a positive nodejs branch, not an early return', () => {
    expect(SRC).not.toMatch(/NEXT_RUNTIME\s*!==\s*'nodejs'/);
    const guard = SRC.indexOf("process.env.NEXT_RUNTIME === 'nodejs'");
    const imp = SRC.indexOf("import('./lib/server/server-errors.server.js')");
    expect(guard).toBeGreaterThan(-1);
    expect(imp).toBeGreaterThan(guard);
  });

  it('on the edge runtime it does nothing', async () => {
    process.env.NEXT_RUNTIME = 'edge';
    const {onRequestError} = await import('../instrumentation.js');
    await expect(onRequestError(new Error('x'), {}, {})).resolves.toBeUndefined();
  });
});
