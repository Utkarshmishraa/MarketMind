'use client';

import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

const DARK_BG = '#0a1310';
const GRID    = '#182920';
const TEXT    = '#9ab5a7';
const ACCENT  = '#54d18a';

function ChartTooltip({ active, payload, label, suffix = '' }) {
  if (!active || !payload?.length) return null;
  return (
    <div style={{ background: '#111e19', border: '1px solid #233b33', padding: '6px 10px', borderRadius: 8, fontSize: 11, fontFamily: 'IBM Plex Mono, monospace' }}>
      <div style={{ color: TEXT, marginBottom: 4 }}>{label}</div>
      {payload.map(p => (
        <div key={p.name} style={{ color: p.color || ACCENT }}>{p.name}: {p.value != null ? Number(p.value).toFixed(2) : '—'}{suffix}</div>
      ))}
    </div>
  );
}

export function RSIPanel({ candles = [], height = 130 }) {
  const data = candles
    .filter(c => c.rsi != null)
    .map(c => ({ date: c.date, rsi: Number(c.rsi) }));

  return (
    <div className="indicator-panel">
      <div className="indicator-label">RSI 14 (Daily)</div>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={{ top: 4, right: 4, left: -28, bottom: 0 }}>
          <CartesianGrid stroke={GRID} strokeDasharray="3 3" />
          <XAxis dataKey="date" hide tick={false} />
          <YAxis domain={[0, 100]} tick={{ fill: TEXT, fontSize: 10 }} />
          <Tooltip content={<ChartTooltip suffix="" />} />
          <ReferenceLine y={70} stroke="var(--down)" strokeDasharray="4 4" strokeWidth={1} />
          <ReferenceLine y={30} stroke="var(--up)" strokeDasharray="4 4" strokeWidth={1} />
          <ReferenceLine y={50} stroke="rgba(255,255,255,0.15)" strokeDasharray="2 6" strokeWidth={1} />
          <Area
            type="monotone" dataKey="rsi" name="RSI"
            stroke={ACCENT} fill="rgba(84,209,138,0.12)" strokeWidth={1.5}
            dot={false} isAnimationActive={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function MACDPanel({ candles = [], height = 130 }) {
  const data = candles
    .filter(c => c.macd != null && c.macdSig != null)
    .map(c => ({
      date: c.date,
      macd: Number(c.macd),
      signal: Number(c.macdSig),
      hist: Number(c.macdHist),
    }));

  return (
    <div className="indicator-panel">
      <div className="indicator-label">MACD (12, 26, 9)</div>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={{ top: 4, right: 4, left: -28, bottom: 0 }}>
          <CartesianGrid stroke={GRID} strokeDasharray="3 3" />
          <XAxis dataKey="date" hide tick={false} />
          <YAxis tick={{ fill: TEXT, fontSize: 10 }} />
          <Tooltip content={<ChartTooltip suffix="" />} />
          <ReferenceLine y={0} stroke="rgba(255,255,255,0.2)" strokeWidth={1} />
          <Bar dataKey="hist" name="Histogram" isAnimationActive={false}
            fill="rgba(84,209,138,0.5)"
            radius={[2, 2, 0, 0]}
          />
          <Area type="monotone" dataKey="macd"   name="MACD"   stroke="#00bcd4" fill="none" strokeWidth={1.5} dot={false} isAnimationActive={false} />
          <Area type="monotone" dataKey="signal" name="Signal" stroke="#ffd700"  fill="none" strokeWidth={1}   dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function VolumePanel({ candles = [], height = 110 }) {
  const data = candles.map(c => ({
    date:   c.date,
    volume: c.volume,
    vma:    c.volMa20,
    bull:   c.close >= c.open ? c.volume : 0,
    bear:   c.close < c.open  ? c.volume : 0,
  }));

  return (
    <div className="indicator-panel">
      <div className="indicator-label">Volume</div>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={{ top: 4, right: 4, left: -28, bottom: 0 }}>
          <CartesianGrid stroke={GRID} strokeDasharray="3 3" />
          <XAxis dataKey="date" hide tick={false} />
          <YAxis tick={{ fill: TEXT, fontSize: 9 }} tickFormatter={v => v >= 1e6 ? `${(v/1e6).toFixed(1)}M` : v >= 1e3 ? `${(v/1e3).toFixed(0)}K` : v} />
          <Tooltip content={<ChartTooltip />} />
          <Bar dataKey="bull" name="Buy vol"  fill="rgba(38,166,154,0.6)"  isAnimationActive={false} stackId="a" />
          <Bar dataKey="bear" name="Sell vol" fill="rgba(239,83,80,0.55)"  isAnimationActive={false} stackId="a" />
          <Area type="monotone" dataKey="vma" name="Vol MA20" stroke="#ffd700" fill="none" strokeWidth={1.5} dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
