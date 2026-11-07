import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  // Same "@/..." alias as jsconfig.json, so component tests (T-256) can import components that use it.
  esbuild: { jsx: 'automatic' }, // components rely on Next's automatic runtime (no React import)
  resolve: { alias: { '@': fileURLToPath(new URL('.', import.meta.url)) } },
  test: {
    // Owner 7 Nov: page tests load a whole module tree; under a shared machine 5 s timed out with nothing wrong (6 files on dd3f65d2). A real hang still fails.
    testTimeout: 20000,
    include: ['tests/**/*.test.{js,jsx,ts,tsx}'],
    setupFiles: ['tests/setup-data-hub.js'],
  },
});
