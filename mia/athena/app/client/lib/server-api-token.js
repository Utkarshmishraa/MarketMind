// Server-only helper for Next route handlers that call the local Python APIs.
// MARKETMIND_API_TOKEN has no NEXT_PUBLIC_ prefix and never enters browser bundles.
export function withLocalApiToken(init = {}) {
  const headers = new Headers(init.headers || {});
  const token = process.env.MARKETMIND_API_TOKEN || '';
  if (token) headers.set('x-marketmind-api-token', token);
  return { ...init, headers };
}
