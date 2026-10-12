/** Read a scalar under `section -> child -> key` from the small YAML subset used by server page config. */
export function nestedYamlValue(fileText, section, child, key) {
  const lines = String(fileText || '').split(/\r?\n/);
  const start = lines.findIndex(line => new RegExp(`^${section}:\\s*(#.*)?$`).test(line));
  if (start < 0) return null;
  let inChild = false, childIndent = null;
  for (let i = start + 1; i < lines.length; i += 1) {
    const line = lines[i];
    if (!line.trim() || /^\s*#/.test(line)) continue;
    const indent = line.length - line.trimStart().length;
    if (indent === 0) break;
    if (!inChild) {
      const match = new RegExp(`^(\\s+)${child}:\\s*(#.*)?$`).exec(line);
      if (match) { inChild = true; childIndent = match[1].length; }
      continue;
    }
    if (indent <= childIndent) break;
    const match = new RegExp(`^\\s+${key}:\\s*"?([^"#]*?)"?\\s*(#.*)?$`).exec(line);
    if (match) return match[1].trim() || null;
  }
  return null;
}
