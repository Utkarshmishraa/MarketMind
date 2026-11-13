// T-3416: Next.js calls onRequestError for every error thrown on the server (pages, layouts, route handlers, server
// actions); it goes to the central log store (lib/server/server-errors.server.js). Node runtime only: the edge runtime
// (middleware) has no file access for the service token, and its errors are the browser's to report.
// T-3436: the import sits INSIDE the NEXT_RUNTIME === 'nodejs' branch so the edge build drops it as dead code; an early
// return does not, and webpack then fails on node:crypto / node:fs in the edge bundle (deploy 469e54ede, 13 Nov).
export async function onRequestError(error, request, context) {
  if (process.env.NEXT_RUNTIME === 'nodejs') {
    const { reportServerError } = await import('./lib/server/server-errors.server.js');
    reportServerError(error, request, context);   // not awaited: the error answer never waits for the log row
  }
}
