// T-3747: the News › Insights page model (pure; tests/mood-view.test.jsx): one card per index (its mood, its parts with
// their record, its positioning figures in the drawer), the day's news flow, your names' moods and the extracted facts.
// Words only; information only.
import {indexEntry} from '@/lib/indices.js';
import {classEffectRows, classWords, extractedRows, moodLine, newsFlowRows, partRows, positioningRows} from './mood-model';

const glance = rows => rows.map(r => ({key: r.key, label: r.label, value: r.value, tone: r.tone, sentence: r.sentence}));

export function insightsCards(model) {
  if (!model) return [];
  const cards = [];
  for (const mood of model.indices || []) {
    const name = indexEntry(mood.symbol)?.label || mood.symbol;
    const line = moodLine(mood);
    cards.push({id: `mood-${mood.symbol}`, title: `${name} mood`, mood, closed: Boolean(mood.market_closed),
      provenance: 'Not yet tested on past data', glance: glance(partRows(mood)),
      foot: [line?.when, line?.notThis, line?.against, mood.record?.label?.text].filter(Boolean).join(' · '),
      detailRows: [...positioningRows(mood), ...classEffectRows(mood)],
      why: 'Each part reads its own data; the mood is their weighted vote. It never changes an idea.'});
  }
  const flow = model.news_flow;
  cards.push({id: 'news-flow', title: "Today's news flow", rows: newsFlowRows(flow),
    na: flow ? '' : 'The news store did not answer.',
    foot: flow ? `Stories of the last ${flow.window_hours} hours, ${flow.stories} in all.` : ''});
  const stocks = model.stocks || [];
  cards.push({id: 'your-names', title: 'Your names',
    glance: stocks.map(m => ({key: m.symbol, label: m.symbol, value: m.label,
      tone: m.tone === 'dec' ? 'dec' : m.tone === 'ok' ? 'ok' : 'info',
      sentence: [moodLine(m)?.title, ...(m.parts || []).filter(p => p.reading != null).map(p => `${p.name}: ${p.reason}`)].join('. ')})),
    na: stocks.length ? '' : model.watch_names === 'UNAVAILABLE' ? 'The watch list could not be read now.' : 'No open position, holding or idea today.'});
  for (const entry of model.extracted || []) {
    const rows = extractedRows(entry);
    cards.push({id: `facts-${entry.symbol}`, title: `${entry.symbol}: extracted facts`, rows, links: true,
      provenance: (entry.items || []).some(x => x.by === 'AI') ? 'AI: read from stored news, check the link' : 'Read from stored news by fixed rules',
      na: entry.status !== 'OK' ? 'The extraction store did not answer.' : rows.length ? '' : 'Nothing extracted from its stored news yet.'});
  }
  return cards;
}

export {classWords};
