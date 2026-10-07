// T-390: a minimal, SAFE markdown renderer for design specs. Text becomes React text nodes only (React escapes it);
// there is no dangerouslySetInnerHTML and raw HTML in the source is shown as literal text. Supported: headings, fenced
// code, paragraphs, bullet and numbered lists (nested by indent), block quotes, tables, rules, `code`, **bold**,
// *italic* and [links](https://...) (http/https only, opened in a new tab).
import styles from './UxDesigns.module.css';

const LIST_RE = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const TABLE_SEP_RE = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/;
const splitRow = (line) => line.trim().replace(/^\|/, '').replace(/\|$/, '').split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, '|'));

/** Markdown text -> block list (pure; exported for tests). */
export function parseBlocks(text) {
  const lines = String(text || '').replace(/\r\n?/g, '\n').split('\n');
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }
    const fence = /^\s*(```|~~~)(.*)$/.exec(line);
    if (fence) {
      const body = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) { body.push(lines[i]); i += 1; }
      i += 1;
      blocks.push({ type: 'code', text: body.join('\n') });
      continue;
    }
    const heading = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (heading) { blocks.push({ type: 'heading', level: heading[1].length, text: heading[2] }); i += 1; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { blocks.push({ type: 'rule' }); i += 1; continue; }
    if (line.trim().startsWith('|') && i + 1 < lines.length && TABLE_SEP_RE.test(lines[i + 1])) {
      const head = splitRow(line);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith('|')) { rows.push(splitRow(lines[i])); i += 1; }
      blocks.push({ type: 'table', head, rows });
      continue;
    }
    if (/^\s*>/.test(line)) {
      const body = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) { body.push(lines[i].replace(/^\s*>\s?/, '')); i += 1; }
      blocks.push({ type: 'quote', text: body.join(' ') });
      continue;
    }
    if (LIST_RE.test(line)) {
      const items = [];
      while (i < lines.length) {
        const m = LIST_RE.exec(lines[i]);
        if (m) { items.push({ indent: m[1].replace(/\t/g, '    ').length, ordered: /\d/.test(m[2]), text: m[3] }); i += 1; continue; }
        // An indented, non-empty line continues the previous item; anything else ends the list.
        if (lines[i].trim() && /^\s+/.test(lines[i]) && items.length) { items[items.length - 1].text += ` ${lines[i].trim()}`; i += 1; continue; }
        break;
      }
      blocks.push({ type: 'list', items: nestItems(items) });
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !LIST_RE.test(lines[i]) && !/^(#{1,6})\s/.test(lines[i])
      && !/^\s*(```|~~~)/.test(lines[i]) && !(lines[i].trim().startsWith('|') && TABLE_SEP_RE.test(lines[i + 1] || ''))
      && !/^\s*>/.test(lines[i])) {
      para.push(lines[i].trim());
      i += 1;
    }
    blocks.push({ type: 'paragraph', text: para.join(' ') });
  }
  return blocks;
}

function nestItems(flat) {
  const root = { children: [], indent: -1 };
  const stack = [root];
  for (const item of flat) {
    const node = { text: item.text, ordered: item.ordered, indent: item.indent, children: [] };
    while (stack.length > 1 && stack[stack.length - 1].indent >= item.indent) stack.pop();
    stack[stack.length - 1].children.push(node);
    stack.push(node);
  }
  return root.children;
}

const INLINE_RE = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\[[^\]]+\]\([^)\s]+\))|(\*[^*\s][^*]*\*)/g;

/** Inline markdown -> React nodes (text only; links limited to http/https). */
export function renderInline(text, keyPrefix = 'i') {
  const out = [];
  let last = 0;
  let n = 0;
  const source = String(text || '');
  for (const match of source.matchAll(INLINE_RE)) {
    if (match.index > last) out.push(source.slice(last, match.index));
    const token = match[0];
    const key = `${keyPrefix}-${n++}`;
    if (match[1]) out.push(<code key={key}>{token.slice(1, -1)}</code>);
    else if (match[2]) out.push(<strong key={key}>{renderInline(token.slice(2, -2), key)}</strong>);
    else if (match[3]) {
      const [, label, href] = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(token);
      out.push(/^https?:\/\//i.test(href)
        ? <a key={key} href={href} target="_blank" rel="noopener noreferrer">{label}</a>
        : <span key={key}>{label} (<code>{href}</code>)</span>);
    } else out.push(<em key={key}>{renderInline(token.slice(1, -1), key)}</em>);
    last = match.index + token.length;
  }
  if (last < source.length) out.push(source.slice(last));
  return out;
}

function ListView({ items, k }) {
  const Tag = items[0]?.ordered ? 'ol' : 'ul';
  return (
    <Tag>
      {items.map((item, idx) => (
        <li key={`${k}-${idx}`}>
          {renderInline(item.text, `${k}-${idx}`)}
          {item.children.length > 0 && <ListView items={item.children} k={`${k}-${idx}c`} />}
        </li>
      ))}
    </Tag>
  );
}

export default function SafeMarkdown({ text }) {
  const blocks = parseBlocks(text);
  return (
    <div className={styles.markdown}>
      {blocks.map((block, idx) => {
        const k = `b${idx}`;
        switch (block.type) {
          case 'heading': {
            // The page owns h1/h2; spec headings start at h3 so the outline stays valid.
            const Tag = `h${Math.min(6, block.level + 2)}`;
            return <Tag key={k}>{renderInline(block.text, k)}</Tag>;
          }
          case 'code': return <pre key={k}><code>{block.text}</code></pre>;
          case 'rule': return <hr key={k} />;
          case 'quote': return <blockquote key={k}>{renderInline(block.text, k)}</blockquote>;
          case 'list': return <ListView key={k} items={block.items} k={k} />;
          case 'table':
            return (
              <div key={k} className={styles.tableWrap}>
                <table>
                  <thead><tr>{block.head.map((cell, c) => <th key={c} scope="col">{renderInline(cell, `${k}h${c}`)}</th>)}</tr></thead>
                  <tbody>{block.rows.map((row, r) => <tr key={r}>{row.map((cell, c) => <td key={c}>{renderInline(cell, `${k}r${r}c${c}`)}</td>)}</tr>)}</tbody>
                </table>
              </div>
            );
          default: return <p key={k}>{renderInline(block.text, k)}</p>;
        }
      })}
    </div>
  );
}
