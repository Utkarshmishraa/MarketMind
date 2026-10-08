// LAN-safe links (review docs/reviews/2026-10/user-direction-2026-10-08-review.md, point 2). A link the BROWSER opens
// must never point at 127.0.0.1/localhost unless the page was opened on this PC: on a phone over home Wi-Fi (read-only
// LAN access at http://<laptop-ip>:3010, T-380) loopback is the phone itself, and :4173 / :3100 are closed (T-381).
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { INSIGHT_LAN_PATH, INSIGHT_PC_URL, aiadLinkFor, insightUrl, onThisPc } from '../lib/lan-links';
import { InsightView } from '../components/InsightEmbed.jsx';
import InsightPage from '../app/insight/page.jsx';
import ResearchWorkspace from '../components/ResearchWorkspace.jsx';
import MarketResearchPanel from '../components/MarketResearchPanel.jsx';

const CLIENT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const loc = (href) => new URL(href);
const PC = loc('http://127.0.0.1:3000/insight');
const PC_NAME = loc('http://localhost:3000/insight');
const PHONE = loc('http://192.168.1.14:3010/insight');
const LOOPBACK_URL = /(127\.0\.0\.1|localhost|\[::1\])/;

describe('lib/lan-links', () => {
  it('treats only loopback hosts as this PC', () => {
    expect(onThisPc(PC)).toBe(true);
    expect(onThisPc(PC_NAME)).toBe(true);
    expect(onThisPc(PHONE)).toBe(false);
    expect(onThisPc(loc('http://mia-box.local:3010/'))).toBe(false);
    expect(onThisPc(null)).toBe(false);   // server render: never assume this PC
  });

  it('offers the original Insight only on this PC', () => {
    expect(insightUrl(PC, '')).toBe(INSIGHT_PC_URL);
    expect(insightUrl(PC_NAME, '')).toBe(INSIGHT_PC_URL);
    expect(insightUrl(PHONE, '')).toBeNull();
    expect(insightUrl(PHONE, 'http://127.0.0.1:4173')).toBeNull();   // an override never sends the phone to loopback
    expect(insightUrl(null, '')).toBeNull();
  });

  it('offers AIAD Knowledge only on this PC', () => {
    expect(aiadLinkFor(PC, 'nifty')).toMatch(/:3100\/\?tab=knowledge&symbol=NIFTY$/);
    expect(aiadLinkFor(PHONE, 'nifty')).toBeNull();
  });
});

describe('Insight embed page', () => {
  it('frames the original Insight on this PC', () => {
    const html = renderToStaticMarkup(<InsightView local url={insightUrl(PC, '')} />);
    expect(html).toContain('<iframe');
    expect(html).toContain(`src="${INSIGHT_PC_URL}"`);
  });

  it('on the phone shows no loopback frame or link, and points to the native Market insights page', () => {
    const html = renderToStaticMarkup(<InsightView local={false} url={insightUrl(PHONE, '')} />);
    expect(html).not.toContain('<iframe');
    expect(html).not.toMatch(LOOPBACK_URL);
    expect(html).toContain(`href="${INSIGHT_LAN_PATH}"`);
  });

  it('server-rendered page (before the browser location is known) contains no loopback URL', () => {
    expect(renderToStaticMarkup(<InsightPage />)).not.toMatch(LOOPBACK_URL);
  });
});

describe('AIAD links in browser components', () => {
  it('server-rendered Research lab and research panel contain no loopback AIAD link', () => {
    expect(renderToStaticMarkup(<ResearchWorkspace />)).not.toMatch(LOOPBACK_URL);
    const panel = renderToStaticMarkup(<MarketResearchPanel symbol="NIFTY" selectedItem={null} indexName="NIFTY 50" onClose={() => {}} />);
    expect(panel).not.toMatch(LOOPBACK_URL);
  });
});

describe('Orchestrator dashboard context panel (mia/orchestrator/dashboard/context-panel.js)', () => {
  const { insightLink } = createRequire(import.meta.url)(path.resolve(CLIENT, '../../../orchestrator/dashboard/context-panel.js'));

  it('links to Insight :4173 on this PC', () => {
    expect(insightLink(loc('http://127.0.0.1:8001/')).href).toBe('http://127.0.0.1:4173/');
    expect(insightLink(loc('http://localhost:3000/orchestrator-ui')).href).toBe('http://localhost:4173/');
  });

  it('over home Wi-Fi links to the same-origin Market insights page, never :4173', () => {
    const link = insightLink(loc('http://192.168.1.14:3010/orchestrator-ui'));
    expect(link.href).toBe('/market-insight');
    expect(link.href).not.toContain('4173');
  });
});

// Guard: browser code (components/, app/ pages; app/api route handlers are server-side and correctly use 127.0.0.1)
// must not contain a literal loopback URL, and every AIAD Knowledge link must sit behind an on-this-PC check.
function sources(dir, skip = []) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (skip.some(s => full.startsWith(s))) continue;
    if (statSync(full).isDirectory()) out.push(...sources(full, skip));
    else if (/\.(js|jsx|mjs)$/.test(name)) out.push(full);
  }
  return out;
}

describe('guard: no loopback URLs in browser code', () => {
  const files = [
    ...sources(path.join(CLIENT, 'components')),
    ...sources(path.join(CLIENT, 'app'), [path.join(CLIENT, 'app', 'api')]),
  ];
  const rel = f => path.relative(CLIENT, f).split(path.sep).join('/');

  it('has no quoted http(s)://127.0.0.1 or localhost URL', () => {
    const literal = /['"`]https?:\/\/(127\.0\.0\.1|localhost|\[::1\])/;
    expect(files.filter(f => literal.test(readFileSync(f, 'utf8'))).map(rel)).toEqual([]);
  });

  it('guards every aiadKnowledgeUrl() link with an on-this-PC check', () => {
    // app/chat/page.jsx is a server redirect that follows the Host header (FT-31, lib/aiad.js aiadBaseFor).
    const SERVER_REDIRECT = ['app/chat/page.jsx'];
    const unguarded = files.filter(f => {
      const text = readFileSync(f, 'utf8');
      return /aiadKnowledgeUrl\(/.test(text) && !/useOnThisPc\(|onLocalPc/.test(text) && !SERVER_REDIRECT.includes(rel(f));
    }).map(rel);
    expect(unguarded).toEqual([]);
  });
});
