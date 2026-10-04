import { useCallback, useMemo, useRef, useState } from 'react';

import { getConsolidatedNews, getMetrics, getSupportedModels } from '@/lib/api-client';

const PAGE_LIMIT = 18;
const MODE_CONFIG = {
  in: {
    query: 'region=IN&large_only=0&include_us_macro=0',
    scopeLabel: 'Scope: India (all caps)',
    overlayLabel: 'Overlay: US macro disabled',
  },
  'in-us': {
    query: 'region=IN&large_only=0&include_us_macro=1',
    scopeLabel: 'Scope: India (all caps)',
    overlayLabel: 'Overlay: US macro enabled',
  },
  us: {
    query: 'region=US&large_only=0&include_us_macro=0',
    scopeLabel: 'Scope: US macro monitor',
    overlayLabel: 'Overlay: standalone macro feed',
  },
};

function asTimestamp(value) {
  if (!value) return 0;
  const time = new Date(value).getTime();
  return Number.isFinite(time) ? time : 0;
}

export function useDashboardData() {
  const [activeMode, setActiveMode] = useState('in-us');
  const [selectedAiModel, setSelectedAiModel] = useState('maximum_accuracy');
  const [selectedMinSources, setSelectedMinSources] = useState('1');

  const [items, setItems] = useState([]);
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(true);
  const [loading, setLoading] = useState(false);

  const [status, setStatus] = useState('Loading news...');
  const [mood, setMood] = useState('');
  const [topFactors, setTopFactors] = useState([]);

  const [supportedModels, setSupportedModels] = useState(['maximum_accuracy', 'balanced', 'fast']);
  const [ops, setOps] = useState({
    dedupeMode: '-',
    ingestion: '-',
    verify: '-',
    latency: '-',
    model: 'maximum_accuracy',
    refresh: '-',
    hardware: '-',
    scheduler: '-',
    db: '-',
    summary: 'Waiting for live telemetry...',
  });
  const inFlightRef = useRef(false);

  const mapConsolidatedCardToFeedItem = useCallback((card, mode) => {
    const sentiment = String(card?.detail?.sentiment || 'neutral').toLowerCase();
    const signal = sentiment === 'positive' ? 'BUY' : sentiment === 'negative' ? 'SELL' : 'WATCH';
    const ticker = card?.detail?.ticker || 'UNMAPPED';
    const keyDrivers = Array.isArray(card?.detail?.keyDrivers) ? card.detail.keyDrivers : [];
    const riskFlags = Array.isArray(card?.detail?.riskFlags) ? card.detail.riskFlags : [];
    const confidence = Number(card?.confidence || 0.5);
    const sourceCount = Number(card?.sourceCount || 1);

    return {
      id: card?.id || `consolidated-${ticker}`,
      consolidatedTicker: ticker,
      title: card?.title || `${ticker} consolidated view`,
      description: card?.summary || 'No consolidated summary available.',
      source: `${sourceCount} independent sources`,
      publishedAt: card?.timestamp || null,
      signal,
      confidence,
      tickers: ticker && ticker !== 'UNMAPPED' ? [ticker] : [],
      region: mode === 'us' ? 'US' : 'IN',
      marketCapBucket: 'LARGE',
      sectors: ['Consolidated'],
      macroFactors: keyDrivers,
      verification: {
        verified: true,
        sources: [],
        sourceCount,
        clusterSize: sourceCount,
      },
      rankScore: Math.round(confidence * 100 + sourceCount * 2),
      whyThisCall: (card?.summaryParts?.[0]) || card?.summary || 'Consolidated from clustered live stories.',
      whySources: Array.isArray(card?.summaryParts) && card.summaryParts.length > 0
        ? card.summaryParts
        : (card?.summary ? [card.summary] : []),
      aiPreview: {
        model: selectedAiModel,
        runId: card?.id || 'run-consolidated',
        keyTakeaways: [
          `Primary ticker: ${ticker}`,
          ...(keyDrivers.length ? [`Key drivers: ${keyDrivers.join(', ')}`] : []),
          ...(riskFlags.length ? [`Risk flags: ${riskFlags.join(', ')}`] : []),
        ],
      },
    };
  }, [selectedAiModel]);

  const loadAiMetrics = useCallback(async () => {
    try {
      const data = await getMetrics();
      const quality = data.quality || {};
      const scheduler = data.scheduler || {};
      const hardware = data.hardware || {};
      const db = data.db || {};

      const gpu = hardware.gpu?.available ? `GPU ${hardware.gpu?.details?.gpu || 'ready'}` : 'GPU unavailable';
      const npu = hardware.npu?.available ? `NPU ${hardware.npu?.backend || 'ready'}` : 'NPU unavailable';
      const schedulerText = scheduler.enabled ? `ON / ${scheduler.intervalMinutes || '?'}m` : 'OFF';
      const dbGb = db.sizeBytes ? (db.sizeBytes / (1024 * 1024 * 1024)).toFixed(2) : '0.00';
      const dbCap = Number(db.storageMaxGb || 0).toFixed(0);

      setOps((prev) => ({
        ...prev,
        hardware: `${gpu} | ${npu}`,
        scheduler: schedulerText,
        db: `${dbGb}GB / ${dbCap}GB`,
        summary: `Quality check: avg source checks=${quality.avgVerificationSources || 0}, duplicate reduction=${Math.round(Number(quality.duplicateCompressionRatio || 0) * 100)}%, average update speed=${quality.avgRefreshDurationMs || 0}ms.`,
      }));
    } catch {
      setOps((prev) => ({ ...prev, hardware: '-', scheduler: '-', db: '-' }));
    }
  }, []);

  const loadNews = useCallback(async (reset = false, options = {}) => {
    const silent = Boolean(options?.silent);
    if (inFlightRef.current) return;
    if (!reset && !hasMore) return;
    inFlightRef.current = true;

    if (!silent) {
      setLoading(true);
      setStatus('Loading news...');
    }
    const startedAt = Date.now();

    try {
      const mode = MODE_CONFIG[activeMode] || MODE_CONFIG['in-us'];
      const nextOffset = reset ? 0 : offset;
      const query = `${mode.query}&ai_model=${encodeURIComponent(selectedAiModel)}&min_sources=${encodeURIComponent(selectedMinSources)}`;
      const cards = await getConsolidatedNews(query);
      const mapped = (cards || [])
        .filter((card) => {
          const ticker = String(card?.detail?.ticker || '').trim().toUpperCase();
          return ticker && ticker !== 'UNMAPPED';
        })
        .map((card) => mapConsolidatedCardToFeedItem(card, activeMode))
        .sort((a, b) => asTimestamp(b.publishedAt) - asTimestamp(a.publishedAt));
      const incoming = reset ? mapped : mapped.slice(nextOffset, nextOffset + PAGE_LIMIT);

      const merged = reset ? incoming : items.concat(incoming);
      setItems(merged);
      setTotal(mapped.length);

      setOffset(merged.length);
      setHasMore(merged.length < mapped.length);

      if (!silent) {
        setStatus(`Loaded ${merged.length} / ${mapped.length} stock-linked consolidated stories`);
      }
      const factorMap = {};
      mapped.forEach((item) => {
        (item.macroFactors || []).forEach((factor) => {
          factorMap[factor] = (factorMap[factor] || 0) + 1;
        });
      });
      const top = Object.entries(factorMap)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 5)
        .map(([factor, count]) => ({ factor, count }));
      setMood(`Coverage: stock-linked view${top.length ? ` | Factors: ${top.map((x) => `${x.factor} (${x.count})`).join(', ')}` : ''}`);
      setTopFactors(top);

      const modelList = getSupportedModels([]);
      setSupportedModels(modelList);
      if (!modelList.includes(selectedAiModel)) {
        setSelectedAiModel(modelList[0]);
      }

      const avgSources = merged.length
        ? (merged.reduce((acc, item) => acc + Number(item?.verification?.sourceCount || 0), 0) / merged.length)
        : 0;

      setOps((prev) => ({
        ...prev,
        dedupeMode: 'ticker-consolidation',
        ingestion: `${mapped.length} stock-linked cards`,
        verify: avgSources ? `${avgSources.toFixed(2)} src/item` : 'n/a',
        latency: `${Math.max(1, Date.now() - startedAt)} ms`,
        model: selectedAiModel,
        refresh: new Date().toLocaleTimeString(),
        summary: `Data trust check: minimum source checks=${selectedMinSources}, stock-linked consolidation enabled, average checks per story=${avgSources ? avgSources.toFixed(2) : 'n/a'}.`,
      }));

      await loadAiMetrics();
    } catch {
      if (!silent) {
        setStatus('Failed to load news');
        setMood('');
        setItems([]);
        setTopFactors([]);
      }
      setOps((prev) => ({
        ...prev,
        dedupeMode: '-',
        ingestion: '-',
        verify: '-',
        latency: '-',
        refresh: '-',
        summary: 'AI Ops paused: AI API unavailable.',
      }));
    } finally {
      inFlightRef.current = false;
      if (!silent) {
        setLoading(false);
      }
    }
  }, [activeMode, hasMore, items, loadAiMetrics, mapConsolidatedCardToFeedItem, offset, selectedAiModel, selectedMinSources]);

  const scope = useMemo(() => {
    const mode = MODE_CONFIG[activeMode] || MODE_CONFIG['in-us'];
    return {
      scopeLabel: mode.scopeLabel,
      overlayLabel: mode.overlayLabel,
      chips: [
        `Mode: ${activeMode}`,
        `Model: ${selectedAiModel}`,
        `Layout: soft-light`,
        `Min Sources: ${selectedMinSources}`,
        `Loaded: ${items.length}`,
        ...topFactors.slice(0, 5).map((entry) => `${String(entry.factor || '').split('-').join(' ')} (${entry.count})`),
      ],
    };
  }, [activeMode, items.length, selectedAiModel, selectedMinSources, topFactors]);

  return {
    activeMode,
    setActiveMode,
    selectedAiModel,
    setSelectedAiModel,
    selectedMinSources,
    setSelectedMinSources,
    supportedModels,
    items,
    total,
    hasMore,
    loading,
    status,
    mood,
    scope,
    ops,
    loadNews,
  };
}
