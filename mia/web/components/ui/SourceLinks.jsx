// T-1548 (live 29 Oct): a cited setting shows its primary sources on screen (title, link, retrieved date), not only in
// the page's data. One helper and one component for the System > Kite rules table and the System > Every setting search.
// The sources come from the server (settings overview `evidence`: the registry's evidence block, or the URL and
// retrieved date its note cites); nothing is typed here.

/** [{href, text, retrieved, line}] for the http(s) sources of a row; [] when it has none. */
export function citationLinks(evidence) {
  return (Array.isArray(evidence) ? evidence : [])
    .filter(e => e && /^https?:\/\//i.test(String(e.url || '')))
    .map(e => {
      const text = e.title || String(e.url).replace(/^https?:\/\//i, '');
      const retrieved = e.retrieved || null;
      return {href: e.url, text, retrieved, line: `${text} · ${retrieved ? `retrieved ${retrieved}` : 'retrieved date not recorded'}`};
    });
}

export function SourceLinks({evidence, className}) {
  const links = citationLinks(evidence);
  if (!links.length) return null;
  return (
    <ul className={className} aria-label="Sources" data-testid="source-links">
      {links.map(l => (
        <li key={l.href}>
          Source: <a href={l.href} target="_blank" rel="noopener noreferrer">{l.text}</a>
          {' · '}{l.retrieved ? `retrieved ${l.retrieved}` : 'retrieved date not recorded'}
        </li>
      ))}
    </ul>
  );
}
