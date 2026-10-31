import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import BanListPanel from '../components/BanListPanel.jsx';
import { loadFnoBanList } from '../lib/api-client.js';
import { buildBanPayload, defaultBanDate, loadedMessage, parseBanListText } from '../lib/ban-list.js';
import { configContext } from './support/config-context.js';

// T-216: manual F&O ban-list load. NSE fixture shape measured 5 Oct 2026 (header names the NEXT trading day).
const NSE_TEXT = 'Securities in Ban For Trade Date 06-OCT-2026:\n1,AMBUJACEM\n2,BANDHANBNK\n3,SAIL\n';
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('ban list parser', () => {
  it('reads the pasted NSE csv and takes the date from the header', () => {
    expect(parseBanListText(NSE_TEXT)).toEqual({ symbols: ['AMBUJACEM', 'BANDHANBNK', 'SAIL'], headerDate: '2026-10-06', invalid: [], tooMany: false });
    expect(parseBanListText('securities in ban for trade date 06-oct-2026:\r\n1, sail\r\n').symbols).toEqual(['SAIL']);
  });

  it('reads one symbol per line and comma-separated lists, uppercased and de-duplicated', () => {
    expect(parseBanListText('sail\nambujacem\nSAIL').symbols).toEqual(['SAIL', 'AMBUJACEM']);
    expect(parseBanListText('sail, M&M; bajaj-auto 3IINFOTECH').symbols).toEqual(['SAIL', 'M&M', 'BAJAJ-AUTO', '3IINFOTECH']);
    expect(parseBanListText('sail').headerDate).toBeNull();
  });

  it('flags invalid tokens instead of dropping them', () => {
    expect(parseBanListText('SAIL, <b>x</b>, 12345').invalid).toEqual(['<b>x</b>', '12345']);
    expect(parseBanListText(`${NSE_TEXT}garbage line here`).invalid).toEqual(['garbage line here']);
    expect(parseBanListText('A'.repeat(33)).invalid).toHaveLength(1);
    const many = Array.from({ length: 501 }, (_, i) => `S${i}`).join(',');
    expect(parseBanListText(many).tooMany).toBe(true);
  });
});

describe('ban list payload', () => {
  it('builds the Orchestrator body with source MANUAL', () => {
    expect(buildBanPayload({ text: NSE_TEXT, date: '2026-10-06', noBans: false })).toMatchObject({
      ok: true, payload: { symbols: ['AMBUJACEM', 'BANDHANBNK', 'SAIL'], as_of: '2026-10-06', source: 'MANUAL' }, summary: '3 symbols' });
  });

  it('"no stocks in ban" is an explicit action; an empty box is not', () => {
    expect(buildBanPayload({ text: '', date: '2026-10-06', noBans: true })).toMatchObject({ ok: true, payload: { symbols: [], as_of: '2026-10-06', source: 'MANUAL' } });
    expect(buildBanPayload({ text: '', date: '2026-10-06', noBans: false }).ok).toBe(false);
    expect(buildBanPayload({ text: 'SAIL', date: '2026-10-06', noBans: true }).ok).toBe(false);
  });

  it('rejects a bad date or symbol with a clear message', () => {
    expect(buildBanPayload({ text: 'SAIL', date: '6 Oct', noBans: false }).error).toContain('trade date');
    expect(buildBanPayload({ text: 'SAIL', date: '2026-02-31', noBans: false }).ok).toBe(false);
    expect(buildBanPayload({ text: 'S AIL!', date: '2026-10-06', noBans: false }).error).toContain('Not a valid symbol');
  });

  it('defaults to the next trading day from the served exchange days (weekends, holidays, special sessions; IST)', () => {
    const { schedule } = configContext();   // the Orchestrator's config/context answer over MIA's real files
    expect(defaultBanDate(new Date('2026-10-06T03:00:00Z'), schedule)).toBe('2026-10-06');   // Tue 08:30 IST
    expect(defaultBanDate(new Date('2026-10-05T12:00:00Z'), schedule)).toBe('2026-10-06');   // Mon 17:30 IST
    expect(defaultBanDate(new Date('2026-10-09T12:00:00Z'), schedule)).toBe('2026-10-12');   // Fri evening -> Mon
    expect(defaultBanDate(new Date('2026-10-10T05:00:00Z'), schedule)).toBe('2026-10-12');   // Saturday
    // time-awareness G10 #3 (old code: weekday skip only): Mon 19 Oct evening -> Wed 21 Oct (Tue 20 Oct NSE holiday);
    // Fri 6 Nov evening -> the Muhurat session Sun 8 Nov (NSE/CMTR/76941)
    expect(defaultBanDate(new Date('2026-10-19T12:00:00Z'), schedule)).toBe('2026-10-21');
    expect(defaultBanDate(new Date('2026-11-06T12:00:00Z'), schedule)).toBe('2026-11-08');
    expect(defaultBanDate(new Date('2026-10-06T03:00:00Z'), null)).toBe('');   // calendar unread: the trader picks
  });

  it('words the result like the server answered', () => {
    expect(loadedMessage({ set: 3, as_of: '2026-10-06' }, 3)).toBe('Loaded 3 symbols for 2026-10-06');
    expect(loadedMessage({ set: 1, as_of: '2026-10-06' }, 1)).toBe('Loaded 1 symbol for 2026-10-06');
  });
});

describe('ban list panel', () => {
  it('warns in its title while the list is missing and never opens itself (T-1141: opening after load shifted the page)', () => {
    const missing = renderToStaticMarkup(<BanListPanel missing today={() => '2026-10-06'} />);
    expect(missing).not.toMatch(/<details[^>]* open/);
    expect(missing).toContain('data-missing="true"');
    expect(text(missing)).toContain("Load F&O ban list · today's list is missing");
    expect(text(missing)).toContain('No stocks in ban');
    expect(missing).toContain('value="2026-10-06"');
    expect(missing).toContain('type="date"');
    const quiet = renderToStaticMarkup(<BanListPanel today={() => '2026-10-06'} />);
    expect(quiet).not.toMatch(/<details[^>]* open/);
    expect(text(quiet)).toContain('Load F&O ban list');
    expect(quiet).not.toContain('missing');
  });

  it('never touches browser storage', () => {
    const storage = { getItem: vi.fn(), setItem: vi.fn() };
    vi.stubGlobal('localStorage', storage);
    renderToStaticMarkup(<BanListPanel missing today={() => '2026-10-06'} />);
    expect(storage.getItem).not.toHaveBeenCalled();
    expect(storage.setItem).not.toHaveBeenCalled();
  });
});

describe('ban list request', () => {
  it('POSTs the payload through the same-origin Orchestrator proxy', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ set: 3, as_of: '2026-10-06', source: 'MANUAL' }) })));
    const payload = { symbols: ['SAIL'], as_of: '2026-10-06', source: 'MANUAL' };
    const result = await loadFnoBanList(payload);
    expect(result.set).toBe(3);
    const [url, init] = fetch.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/orchestrator\/ban-list$/);
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual(payload);
  });

  it('surfaces the server error text', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 422, json: async () => ({ detail: "Invalid ban-list payload: invalid symbol 'X Y'" }) })));
    await expect(loadFnoBanList({ symbols: ['X Y'] })).rejects.toThrow("Invalid ban-list payload: invalid symbol 'X Y'");
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 403, json: async () => { throw new Error('not json'); } })));
    await expect(loadFnoBanList({ symbols: [] })).rejects.toThrow('HTTP 403');
  });
});
