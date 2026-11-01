import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import AtmSignalsTable from '../components/market-insight/AtmSignalsTable';
import {ConfluenceView} from '../components/market-insight/OptionConfluenceTab';
import * as F from './market-insight-fixtures';
const noop=()=>{};
describe('Options chart control names',()=>{
  it.each(['matrix','confluence'])('names the contract for every %s call/put chart button',kind=>{
    const html=render(kind==='matrix' ? <AtmSignalsTable data={F.ATM} session={F.OPEN} now={F.NOW} onOpenChart={noop} /> : <ConfluenceView symbol="NIFTY" range={2} filter="ALL" data={F.CONFLUENCE} loading={false} setSymbol={noop} setRange={noop} setFilter={noop} session={F.OPEN} now={F.NOW} onOpenChart={noop} />);
    const chartButtons=[...html.matchAll(/<button\b([^>]*)>(CE(?: 5m)?|PE(?: 5m)?|View 5m chart)<\/button>/g)];
    expect(chartButtons.length).toBeGreaterThan(0);
    for(const button of chartButtons) expect(button[1]).toMatch(/aria-label="Open [^"]+ (call|put) chart"/);
    for(const button of html.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)) expect(Boolean(button[1].match(/aria-label="[^"]+"/) || /[a-zA-Z0-9]/.test(button[2].replace(/<[^>]+>/g,'')))).toBe(true);
  });
});
