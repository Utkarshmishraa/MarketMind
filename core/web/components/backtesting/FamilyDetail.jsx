'use client';
// T-3273: one family's detail in the drawer: its grade and why, the equity curve (backtest trades after costs summed by
// month, the server's), live paper against the backtest, the long run by market trend, the loss filters and the real
// option prices (owner 9 Nov 2026: restored), its rules (the register: stage, rule version, go-live, rule
// changes) and the newest example wins and stops with a chart link each. Every figure is the server's (./view-model).
import {useQueryClient} from '@tanstack/react-query';
import {Sparkline} from '@/components/ui';
import {useOnThisPc} from '@/lib/app-access';
import {curveOf, gapRows, registerRowOf} from './view-model';
import {exampleRows} from './model';
import {boundText, horizonText} from './evidence-model';
import {fixed} from '@/lib/ui-core/money.js';
import {FamilyRules} from './FamilyRules';
import FamilyTrend from './family-trend';   // owner 9 Nov 2026: restored
import {VIEW_KEY} from './use-backtest-view';
import own from './BacktestScreens.module.css';

/** A contract may break after its symbol (BAJAJ-AUTO / 26OCT9000PE), never inside either part. */
function Traded({symbol, traded}) {
  const s = String(symbol || ''), t = String(traded || '');
  return s && t.startsWith(s) && t !== s ? <>{s}<wbr />{t.slice(s.length)}</> : t;
}

/** The newest example wins and stops, each with a link to the chart at its entry. */
export function Examples({rows}) {
  if (!rows.length) return <p className={own.line}>No example trades stored yet</p>;
  return <div className={own.examplesWrap}><table className={own.examples} data-testid="backtest-examples">
    <thead><tr><th scope="col">Entry (IST)</th><th scope="col">Traded</th><th scope="col">Entry · stop · T1</th><th scope="col">Lot</th><th scope="col">Result</th><th scope="col">Net</th><th scope="col"><span className={own.sr}>Chart</span></th></tr></thead>
    <tbody>{rows.map(t => <tr key={t.key} data-kind={t.kind}>
      <td>{t.entry}</td><th scope="row" title={t.symbol}><Traded symbol={t.symbol} traded={t.traded} /></th>
      <td>{t.levels.split(' · ').map((v, i) => <span key={i} className={own.level}>{v}</span>)}</td>
      <td data-testid="example-lot">{t.lot}</td><td>{t.result}</td><td><span className={own.fig} data-tone={t.netTone}>{t.net}</span></td>
      <td><a className={own.jump} href={t.chart}>Chart ↗</a></td>
    </tr>)}</tbody>
  </table></div>;
}

function Facts({rows, label}) {
  return <dl className={own.dfacts} aria-label={label}>{rows.map(f => <div key={f.key} data-fact={f.key}><dt>{f.label}</dt><dd>{f.value}</dd></div>)}</dl>;
}

export default function FamilyDetail({row, view}) {
  const owner = useOnThisPc() === true;
  const client = useQueryClient();
  const curve = curveOf(row.raw?.curve, view?.parts?.curves?.state);
  const reg = registerRowOf(row);
  const hold = horizonText(row.raw?.horizon);
  const bound = boundText(row.raw);
  const examples = exampleRows(row.raw?.examples);
  // T-3547: figures that count modelled trades are estimates, said beside them with the upper-bound warning
  const est = v => (row.estimate && v !== '—' ? `${v} (estimate)` : v);
  return <div data-testid="backtest-family-detail" data-family={row.key}>
    <Facts label={`${row.name}: key numbers`} rows={[
      {key: 'grade', label: 'Grade', value: row.earned ? `${row.badge.word} · ${row.earned.text}` : row.badge.word},
      {key: 'trades', label: 'Trades', value: row.trades},
      {key: 'win', label: 'Hit target 1', value: est(row.win)}, {key: 'result', label: 'A trade after costs', value: est(row.result)},
      ...(hold ? [{key: 'hold', label: 'Held', value: hold.short}] : []), {key: 'run', label: 'Last run', value: row.lastRun}]} />
    {row.earned ? <p className={own.line} data-testid="family-grade-basis" data-layer={row.earned.layer}>
      The grade is {row.earned.text}{row.estimate ? '; the trades, hit rate and result above also count modelled trades' : ''}</p> : null}
    {bound ? <p className={own.line} data-testid="family-upper-bound">
      {row.raw?.modelled_trades ? `Estimates: ${fixed(row.raw.modelled_trades, 0)} of ${row.trades} trades are on modelled option prices. ` : 'Estimates: '}{bound}</p> : null}
    <p className={own.line} data-testid="family-grade-why">{[row.why, row.missing.length ? `Missing: ${row.missing.join(', ')}` : ''].filter(Boolean).join('. ')}</p>
    {row.raw?.kind === 'RECENT_ONLY' ? <p className={own.line}>Recent sessions only: not a long-run figure</p> : null}

    <h3 className={own.sub}>Equity curve</h3>
    <p className={own.curve} data-testid="family-curve"><Sparkline points={curve.points} label={`${row.name}: equity curve after costs`} width={240} height={48} /> <span className={own.line}>{curve.text}</span></p>

    <h3 className={own.sub}>Live against backtest</h3>
    <table className={`${own.table} ${own.wide}`} data-testid="family-gap"><thead><tr><th scope="col">Figure</th><th scope="col">Backtest</th><th scope="col">Live paper</th></tr></thead>
      <tbody>{gapRows(row).map(g => <tr key={g.key}><th scope="row">{g.label}</th><td>{g.backtest}</td><td>{g.live}</td></tr>)}</tbody></table>

    <FamilyTrend raw={row.raw} recent={view?.families?.recent} />

    <h3 className={own.sub}>Rules</h3>
    {reg ? <FamilyRules row={reg} side={row.side} owner={owner} onChanged={() => client.invalidateQueries({queryKey: VIEW_KEY('families')})} />
      : <p className={own.line}>Rules and live results could not be read{view?.parts?.register?.reason ? ` (${view.parts.register.reason})` : ''}</p>}

    {examples.length || row.raw?.examples ? <><h3 className={own.sub}>Newest example wins and stops</h3><Examples rows={examples} /></> : null}
  </div>;
}

