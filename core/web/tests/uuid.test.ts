import { describe, expect, it, vi } from 'vitest';
import { randomId } from '../lib/uuid';

describe('randomId on an insecure page', () => {
  it('works when crypto.randomUUID is missing and returns a v4-shaped id', () => {
    vi.stubGlobal('crypto', { getRandomValues: (a) => { for (let i = 0; i < a.length; i += 1) a[i] = (i * 37) % 256; return a; } });
    const id = randomId();
    expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    vi.unstubAllGlobals();
  });
  it('works with no crypto at all', () => {
    vi.stubGlobal('crypto', undefined);
    expect(randomId()).toHaveLength(36);
    vi.unstubAllGlobals();
  });
});
