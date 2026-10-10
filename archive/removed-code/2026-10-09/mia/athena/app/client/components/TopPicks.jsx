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

function sanitizeHeadline(value) {
  return String(value || '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'")
    .replace(/\s+/g, ' ')
    .trim();
}

export default function TopPicks({ items, onOpen }) {
  const picks = (items || []).slice(0, 3);
  if (!picks.length) return null;

  return (
    <section className="top-picks">
      <div className="panel-row" style={{ marginBottom: 8 }}>
        <div>
          <div className="panel-title">Top Picks</div>
          <div className="panel-sub">Highest-ranked opportunities first, with plain-language reasons.</div>
        </div>
      </div>

      <div className="top-picks-row">
        {picks.map((item) => (
            <article key={item.id} className="pick-card" onClick={() => onOpen(item.consolidatedTicker || item.tickers?.[0] || item.id)}>
            <div className="row">
              <span className={`signal ${item.signal || 'HOLD'}`}>{item.signal || 'HOLD'} · score {Math.round((item.confidence || 0) * 100)}</span>
              <span className="meta-chip">Score {Number(item.rankScore || 0).toFixed(1)}</span>
            </div>
            <h3 className="headline">{sanitizeHeadline(item.title) || 'Untitled story'}</h3>
            <div className="desc">{sanitizeHeadline(item.whyThisCall) || 'Ranked by an uncalibrated source-agreement score (rule-based, unproven).'}</div>
            {(item.tickers || []).length > 0 && (
              <div className="tags">
                {(item.tickers || []).map((t) => <span key={t} className="tag">{t}</span>)}
              </div>
            )}
            <div className="spark">
              {sparkHeights(item).map((value, index) => (
                <span key={index} className="spark-bar" style={{ height: `${Math.max(5, Math.round(value * 0.18))}px` }} />
              ))}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
