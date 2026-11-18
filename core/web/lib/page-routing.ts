/** Next.js page search parameters: each key holds one value, several, or none. */
export type SearchParams = Record<string, string | string[] | undefined>;

/** Build a local canonical route while retaining valid Next.js search parameters. */
export function withSearchParams(pathname: string, searchParams: SearchParams | null = {}): string {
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
