"""T-1138 (owner 20 Oct 2026: "instead of json i want human readable text of what is happening with the system ... output
text and then save json for urself"): one plain-English console line per log record, for `docker logs`.

    WARN  Ideas list was slow to build: 1.30 s

Docker already shows the time and the container (owner 20 Oct: "extra time, service name, extra details can be trimmed
and make it more informative like what the system is doing for the user"), so the line is the level and one sentence.

The structured copy is unchanged: every record still goes to the central Operations collector (CentralHandler), and
MIA_LOG_FORMAT=json restores JSON lines on the console. Redaction happens before this text is built (same dict).
"""
from __future__ import annotations

import re
LEVEL = {'DEBUG': 'DEBUG', 'INFO': 'INFO', 'WARNING': 'WARN', 'ERROR': 'ERROR', 'CRITICAL': 'CRIT'}

# The frequent events (live logs, 20 Oct) in plain words; {name} is filled from the message's key=value pairs.
PHRASES = {
    'monitor_build_slow': 'Ideas refresh took {total_s} s (target under 1 s)',
    'premarket_plan_source_unavailable': 'Pre-market plan: a source is unavailable',
    'side_store_migration': 'Database: side store migrated',
    'schema_bootstrap_started': 'Database: checking tables',
    'schema_bootstrap_completed': 'Database: tables ready',
    'ticker_scanner_starting': 'Scanner: starting', 'ticker_scanner_started': 'Scanner: running',
    # T-3476: the ai service's one state line per news turn (aiad.news.job.tick)
    'news_state': 'News: run {run}, {new} new of {stored} stories, {sources} feeds answered, briefing {briefing},'
                  ' next run in {next_in_s} s',
    'news_scheduler_starting': 'News: starting', 'news_scheduler_started': 'News: running',
    # T-1467: the error says which (a ConnectError / ReadTimeout is the network or the server, not the Kite login)
    'personal_positions_unavailable': 'Your Kite positions could not be read ({error})',
    'personal_positions_unavailable_recovered': 'Your Kite positions are read again ({failures} failed reads over {over_s} s)',
    'order_history_poll_failed_recovered': 'Order history poll works again ({failures} failures over {over_s} s)',
    'snapshot_failed': 'Option chain snapshot of {symbol} failed ({error})',
    'snapshot_failed_recovered': 'Option chain snapshots of {symbol} recorded again ({failures} failures over {over_s} s)',
    'personal_sync_requested': 'Your trades: sync from Kite requested',
    'kite_session_invalid': 'Kite session is not valid: log in from System > Open Kite login',
    'engine_started': 'data collector started',
    'gap_detected': 'Market data gap found: {symbols} symbols, {minutes} minutes (refilling)',
    'ws_reconnected': 'Kite live feed reconnected after {gap_seconds} s',
    # T-1188 (spec 16): decision outcome, Desk actions, feed state and research runs (one line per event)
    'decision_outcome': 'Decision {outcome} for {symbol}',
    # T-2593: one line per gate verdict (PASS / BLOCK), why, the strategy and the policy version it was judged with
    # T-3417: the backtest rebuild's start / heartbeat / finish / stop, each a ready sentence (field `line`)
    'backtest_rebuild_started': '{line}', 'backtest_rebuild_heartbeat': '{line}',
    'backtest_rebuild_finished': '{line}', 'backtest_rebuild_stopped': '{line}',
    'backtest_gate_verdict': 'Gate {outcome} for {family} on {symbol}: {reason} (policy {policy_version}, {mode})',
    'desk_action': 'Ideas {action} on {symbol}',
    'ws_connected': 'Kite live feed connected',
    'backtest_gate_certify_started': 'Research: certification run started',
    'backtest_gate_certify': 'Research: certification run finished',
    'backtest_gate_cache_started': 'Research: gate cache build started',
    'backtest_gate_cache_written': 'Research: gate cache written',
    # Spec 16 (market data, infrastructure, Ideas monitoring): one line per state change, never per tick
    'ws_disconnected': 'Kite live feed {state}',
    'ws_stale': 'Kite live feed silent for {age_s} s (reconnecting)',
    'gap_refilled': 'Market data gap refilled: {refilled} of {symbols} symbols',
    'gap_backfilled': 'Market data gap refilled: {symbols} symbols',
    'watch_subscription_changed': 'Live price watch changed: {added} added, {dropped} dropped ({watching} watched)',
    'tick_persist_failed': 'Market data could not be saved ({error})',
    'queue_overflow': 'Market data queue full: {dropped} ticks dropped (refill follows)',
    # T-2137: the queue was full, so ticks went to the disk spool instead (none lost); {spilled} counts since start
    'queue_spilled': 'Market data queue full: {spilled} ticks saved to disk instead (none lost)',
    'worker_failing': 'Service degraded: {worker} is failing',
    'worker_recovered': 'Service recovered: {worker} works again',
    'desk_monitoring': 'Ideas monitoring of {symbol}: {from_state} -> {to_state}',
    'alert_fired': 'Alert {kind} on {subject}',
    'monitoring_recovered': 'Ideas monitoring works again',
}
STAGE_WORDS = {'build': 'building the list', 'annotate': 'checking each idea', 'quote_feed': 'reading quotes',
               'render': 'preparing the page'}
_EVENT = re.compile(r'^([a-z][a-z0-9_]+)(?:\s+(.*))?$', re.S)
_KV = re.compile(r'([A-Za-z_][\w.]*)=("[^"]*"|\S+)')


# T-1502: extra fields are never cut silently. They all show while the line stays within TAIL_BUDGET characters; past
# that, the rest is counted ("+2 more"), and the fields that say what went wrong (KEEP) get the space first.
TAIL_BUDGET = 240
VALUE_MAX = 120
KEEP = ('error', 'exception', 'exc', 'reason', 'status', 'code', 'detail')


def _tail(pairs) -> str:
    """'a 1, b 2, +3 more' from (key, value) pairs, within TAIL_BUDGET; the KEEP keys win the space first."""
    items = []
    for k, v in pairs:
        v = str(v)
        if len(v) > VALUE_MAX:
            v = v[:VALUE_MAX - 1] + '…'
        items.append((k, f'{k.replace("_", " ")} {v}'))
    order = sorted(range(len(items)), key=lambda i: (items[i][0].lower() not in KEEP, i))
    chosen, used = set(), 0
    for i in order:
        cost = len(items[i][1]) + 2
        if used + cost <= TAIL_BUDGET or not chosen:
            chosen.add(i)
            used += cost
    shown = [items[i][1] for i in range(len(items)) if i in chosen]
    if len(items) > len(chosen):
        shown.append(f'+{len(items) - len(chosen)} more')
    return ', '.join(shown)


def _words(event: str) -> str:
    text = event.replace('_', ' ').strip()
    return text[:1].upper() + text[1:]


def sentence(message: str, event: str | None = None, fields: dict | None = None) -> str:
    """'monitor_build_slow total_s=1.2 view=full' -> 'Ideas list was slow to build: 1.2 s (view full)'.
    T-1196: ``fields`` (the record's structured fields) fill a phrase's {placeholders} too, so an event whose values
    arrive as fields never prints braces; fields a phrase used are not repeated."""
    return _render(message, event, fields)[0]


def _render(message: str, event: str | None, fields: dict | None) -> tuple[str, set]:
    """(sentence, the field names it already shows)."""
    message = (message or '').strip()
    fields = fields or {}
    m = _EVENT.match(message)
    name = event or (m.group(1) if m else None)
    rest = (m.group(2) or '') if m and (event is None or m.group(1) == event) else ('' if event and message == event else message)
    pairs = dict((k, v.strip('"')) for k, v in _KV.findall(rest))
    if name == 'monitor_build_slow' and pairs:   # owner 20 Oct: say which part of the Desk refresh was slow
        stages = {k: float(v) for k, v in pairs.items() if k not in ('total_s', 'view', 'segment') and '.' not in k
                  and re.fullmatch(r'[0-9.]+', v)}
        if stages:
            worst = max(stages, key=stages.get)
            return (f"Ideas refresh took {pairs.get('total_s', '?')} s (target under 1 s); slowest part: "
                    f"{STAGE_WORDS.get(worst, worst.replace('_', ' '))} {stages[worst]:.2f} s"), set()
    if name in PHRASES and PHRASES[name] == '{line}' and fields.get('line'):   # T-3417: a ready plain sentence
        return str(fields['line']), set(fields)
    if name in PHRASES:
        values = {**{k: _text(v) for k, v in fields.items()}, **pairs}   # the message's own pairs win
        used = set(re.findall(r'{(\w+)}', PHRASES[name]))
        try:
            text = PHRASES[name].format(**values)
        except (KeyError, IndexError, ValueError):   # a value is missing: the phrase up to its first placeholder
            text = re.split(r'[:(]?\s*\{', PHRASES[name])[0].rstrip(' :(')
            used = set()
        extra = _tail((k, v) for k, v in pairs.items() if k not in used)
        return text + (f' ({extra})' if extra else ''), used & set(fields)
    if name and (m or event):
        extra = _tail(pairs.items())
        tail = rest if not pairs else ''
        return _words(name) + (f': {extra}' if extra else '') + (f' {tail}' if tail and not extra else ''), set()
    return message, set()


def _text(value) -> str:
    if isinstance(value, (list, tuple, set)):
        return ', '.join(str(v) for v in value)
    return str(value)


def text_line(rec: dict) -> str:
    """One console line from the same dict the JSON handler builds (ts, level, service, logger, message, ...)."""
    level = LEVEL.get(rec.get('level', ''), rec.get('level', ''))
    fields = rec.get('fields') or {}
    words, used = _render(rec.get('message', ''), rec.get('event'), fields)
    rest = [(k, v) for k, v in fields.items() if k not in used]
    if rest:
        words += f' ({_tail(rest)})'
    line = f"{level:<5} {words}"   # time, container and code location: shown by Docker / kept in the central collector
    if rec.get('traceback'):
        line += '\n' + '\n'.join('    ' + t for t in str(rec['traceback']).rstrip().splitlines()[-12:])
    return line
