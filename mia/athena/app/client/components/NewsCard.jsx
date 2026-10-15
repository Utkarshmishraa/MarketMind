import {istDateTime, timestampAge} from '@/lib/ist-format';

function sparkHeights(item) {
  const confidencePct = Math.max(10, Math.round(Number(item.confidence || 0) * 100));
  const sourceCount = Number(item?.verification?.sourceCount || 0);
  const rankScore = Number(item.rankScore || 0);
  const factorCount = (item.macroFactors || []).length;
  return [
    Math.min(100, confidencePct),
    Math.min(100, 22 + sourceCount * 14),
    Math.min(100, 24 + factorCount * 10),
    Math.min(100, rankScore),
    Math.min(100, Math.round((confidencePct + Math.min(100, rankScore)) / 2)),
  ];
}

function sanitizeFeedText(value, maxLen) {
  const text = String(value || '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'")
    .replace(/https?:\/\/\S+/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  if (!maxLen || text.length <= maxLen) return text;
  return `${text.slice(0, maxLen - 1)}…`;
}

export function formatStoryTime(value, now = Date.now()) {
  if (!value) return 'Time unknown';
  const ts = new Date(value).getTime();
  if (!Number.isFinite(ts)) return 'Time unknown';
  const reading = timestampAge(value, now);
  const deltaSec = Math.round(reading.seconds);
  const absolute = `${istDateTime(value)} IST`;
  if (reading.title) return `0 s ago · ${absolute}`;
  if (deltaSec < 60) return `just now · ${absolute}`;
  if (deltaSec < 3600) return `${Math.round(deltaSec / 60)}m ago · ${absolute}`;
  if (deltaSec < 86400) return `${Math.round(deltaSec / 3600)}h ago · ${absolute}`;
  return `${Math.round(deltaSec / 86400)}d ago · ${absolute}`;
}

// Parse one evidence sentence from the consolidation pipeline into a structured row.
// Format: "N related stories consolidated for TICKER; M independent source checks;
//          top view: SIGNAL idea because M sources agree and confidence is X%. Key driver: DRIVER."
function parseEvidenceRow(part) {
  if (!part) return null;
  const m = part.match(
    /^(\d+) related stories? consolidated for ([^(;]+?)(?:\s*\(([^)]+)\))?;\s*(\d+) independent source checks?;\s*top view:\s*(\w+) idea because .+? confidence is (\d+)%\.\s*Key driver:\s*(.+?)\.?$/i,
  );
  if (!m) return null;
  return {
    stories: Number(m[1]),
    ticker: m[2].trim(),
    subject: (m[3] || m[2] || '').trim(),
    sources: Number(m[4]),
    signal: m[5].toUpperCase(),
    confidence: Number(m[6]),
    driver: m[7].trim(),
  };
}

// Deduplicate by ticker (keep highest confidence per ticker), then sort by confidence desc.
function buildEvidenceRows(whySources) {
  if (!Array.isArray(whySources) || !whySources.length) return [];
  const byTicker = {};
  for (const part of whySources) {
    const row = parseEvidenceRow(part);
    if (!row) continue;
    const existing = byTicker[row.ticker];
    if (!existing || row.confidence > existing.confidence) {
      byTicker[row.ticker] = row;
    }
  }
  return Object.values(byTicker).sort((a, b) => b.confidence - a.confidence);
}

const SIGNAL_COLOR = { BUY: '#26a69a', SELL: '#ef5350', WATCH: '#ff9500', HOLD: '#888' };

function EvidenceTable({ whySources }) {
  const rows = buildEvidenceRows(whySources);
  if (!rows.length) return null;

  const shown = rows.slice(0, 5);
  const extra = rows.length - shown.length;

  return (
    <div className="evidence-wrap">
      <div className="evidence-header">
        Evidence · {rows.length} ticker{rows.length !== 1 ? 's' : ''} ·{' '}
        {whySources.length} consolidated report{whySources.length !== 1 ? 's' : ''}
      </div>
      <table className="evidence-table">
        <thead>
          <tr>
            <th>Stock/Story</th>
            <th>Ticker</th>
            <th>Signal</th>
            <th>Conf.</th>
            <th>Src</th>
            <th>Key driver</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((row) => (
            <tr key={row.ticker}>
              <td className="ev-driver">{row.subject || '—'}</td>
              <td className="ev-ticker">{row.ticker === 'UNMAPPED' ? '—' : row.ticker}</td>
              <td>
                <span className="ev-signal" style={{ color: SIGNAL_COLOR[row.signal] || '#888' }}>
                  {row.signal}
                </span>
              </td>
              <td className="ev-conf" title="Uncalibrated score, not a probability">{row.confidence}</td>
              <td className="ev-src">{row.sources}</td>
              <td className="ev-driver">{row.driver === 'no strong macro trigger' ? '—' : row.driver}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {extra > 0 && (
        <div className="evidence-more">+{extra} more ticker{extra !== 1 ? 's' : ''}</div>
      )}
    </div>
  );
}

export default function NewsCard({ item, onOpen }) {
  const signal = item.signal || 'HOLD';
  const confidence = Math.round((item.confidence || 0) * 100);
  const title = sanitizeFeedText(item.title, 180) || 'Untitled story';
  const description = sanitizeFeedText(item.description, 300) || '';

  // Structured key takeaways from aiPreview
  const keyTakeaways = item.aiPreview?.keyTakeaways || [];
  const primaryTicker = keyTakeaways.find(t => t.startsWith('Primary ticker:'))?.replace('Primary ticker:', '').trim();
  const keyDrivers = keyTakeaways.find(t => t.startsWith('Key drivers:'))?.replace('Key drivers:', '').trim();
  const riskFlags = keyTakeaways.find(t => t.startsWith('Risk flags:'))?.replace('Risk flags:', '').trim();

  // Evidence rows from whySources (structured) or fallback to whyThisCall (plain text)
  const whySources = item.whySources || [];
  const hasEvidence = whySources.length > 1 || buildEvidenceRows(whySources).length > 0;
  const publishedLabel = formatStoryTime(item.publishedAt);

  return (
    <article className="card news-card" onClick={() => onOpen?.(item.consolidatedTicker || item.tickers?.[0] || item.id)}>
      {/* ── Header ─────────────────────────────── */}
      <div className="row">
        <span className={`signal ${signal}`} title="Uncalibrated score, not a probability">{signal} · score {confidence}</span>
        <span className="meta-chip">Top Score {Number(item.rankScore || 0).toFixed(1)}</span>
        <span className="meta-chip">{Number(item?.verification?.sourceCount || 0)} independent sources</span>
      </div>

      <div className="row" style={{ marginTop: 4 }}>
        <span className="meta-chip">{item.region || 'IN'}</span>
        <span className="meta-chip">{item.marketCapBucket || 'LARGE'}</span>
        <span className="meta-chip" title={timestampAge(item.publishedAt).title || item.publishedAt || 'No timestamp available'} style={{ marginLeft: 'auto', maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {publishedLabel}
        </span>
      </div>

      {/* ── Headline ───────────────────────────── */}
      <h3 className="headline">{title}</h3>
      {description && <div className="desc">{description}</div>}

      {/* ── Ticker + macro tags ─────────────────── */}
      {(item.tickers || []).length > 0 && (
        <div className="tags">
          {(item.tickers || []).map((t) => <span key={t} className="tag">{t}</span>)}
        </div>
      )}
      {(item.macroFactors || []).length > 0 && (
        <div className="tags">
          {(item.macroFactors || []).map((f) => <span key={f} className="tag muted">{f}</span>)}
        </div>
      )}

      {/* ── Evidence table (replaces raw pipe text) */}
      {hasEvidence ? (
        <EvidenceTable whySources={whySources} />
      ) : (
        <div className="why">
          {item.whyThisCall || 'Open this card to see the full analysis.'}
        </div>
      )}

      {/* ── Sparkline ──────────────────────────── */}
      <div className="spark">
        {sparkHeights(item).map((value, index) => (
          <span key={index} className="spark-bar" style={{ height: `${Math.max(5, Math.round(value * 0.18))}px` }} />
        ))}
      </div>

      {/* ── AI insight line ─────────────────────── */}
      <div className="ai-insight-row">
        {primaryTicker && primaryTicker !== 'UNMAPPED' && (
          <span className="ai-ticker">{primaryTicker}</span>
        )}
        {keyDrivers && keyDrivers !== 'No dominant macro driver' && (
          <span className="ai-meta">Drivers: {keyDrivers}</span>
        )}
        {riskFlags && riskFlags !== 'No dominant risk flag detected' && (
          <span className="ai-risk">⚠ {riskFlags}</span>
        )}
        {!primaryTicker && !keyDrivers && !riskFlags && (
          <span className="ai-meta">Click to open full analysis</span>
        )}
      </div>
    </article>
  );
}
