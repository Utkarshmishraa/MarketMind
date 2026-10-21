/** Load a page-scoped JSON preference object, retaining defaults if storage or JSON is unavailable. */
export function loadMergedPreference(key, fallback, storage) {
  try {
    const saved = (storage ?? globalThis.localStorage)?.getItem(key) || '{}';
    return {...fallback, ...JSON.parse(saved)};
  } catch {
    return fallback;
  }
}
