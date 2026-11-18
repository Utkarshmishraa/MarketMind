// T-2498: the ONE rule for a link whose address comes from outside (news feeds, library documents, citations): only an
// absolute http(s) address becomes an href. React 18 still renders a `javascript:` href, so a hostile feed entry would
// run script in the app's origin on a click. null = show the text without a link.
export function safeHttpUrl(value: unknown): string | null {
  try {
    const url = new URL(String(value ?? ''));
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null;
  } catch {
    return null;
  }
}
