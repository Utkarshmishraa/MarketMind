'use client';
// T-1612: the Development page's "Architecture" view slot. The current-architecture view (T-1611) is built in
// components/development/architecture/ArchitectureView by another ticket; this slot mounts it when that file exists and
// otherwise says it is not built yet, so neither ticket waits for the other. The lookup is a webpack context over this
// folder filtered to that one file: when the file is absent the context is empty and the build still passes (a plain
// import of a missing file would fail the build). Outside webpack (vitest renders) there is no require.context.
import dynamic from 'next/dynamic';

// webpack replaces this call at build time; under vitest `require.context` does not exist and the probe answers null
// (a capability check, not an error path: the page then shows the "not built yet" note).
function architectureContext() {
  try {
    // eslint-disable-next-line no-undef
    return require.context('./', true, /^\.\/development\/architecture\/ArchitectureView\.(jsx|tsx|js|ts)$/, 'lazy');
  } catch {
    return null;
  }
}
const context = architectureContext();
const key = context ? context.keys()[0] : undefined;

export const ARCHITECTURE_VIEW_AVAILABLE = Boolean(key);

const ArchitectureView = key
  ? dynamic(() => context(key).then(mod => mod.default || mod.ArchitectureView), {ssr: false,
    loading: () => <p data-architecture-slot="loading">Loading the current architecture…</p>})
  : null;

export default function DevelopmentArchitectureSlot() {
  if (!ArchitectureView) {
    return <p data-architecture-slot="missing">Architecture view not built yet. The current-architecture diagrams will appear here once they are built; the target diagrams are linked above.</p>;
  }
  return <div data-architecture-slot="ready"><ArchitectureView /></div>;
}
