/** Build a local canonical route while retaining valid Next.js search parameters. */
export function withSearchParams(pathname, searchParams = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(searchParams || {})) {
    const values = Array.isArray(value) ? value : [value];
    for (const item of values) {
      if (typeof item === 'string') query.append(key, item);
    }
  }
  const suffix = query.toString();
  return suffix ? `${pathname}?${suffix}` : pathname;
}
