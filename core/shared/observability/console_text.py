"""T-1138 (owner 20 Oct 2026: "instead of json i want human readable text of what is happening with the system ... output
text and then save json for urself"): one plain-English console line per log record, for `docker logs`.

    WARN  Ideas list was slow to build: 1.30 s

Docker already shows the time and the container (owner 20 Oct: "extra time, service name, extra details can be trimmed
and make it more informative like what the system is doing for the user"), so the line is the level and one sentence.

The structured copy is unchanged: every record still goes to the central Operations collector (CentralHandler), and
MIA_LOG_FORMAT=json restores JSON lines on the console. Redaction happens before this text is built (same dict).

T-3807 (owner 17 Nov 2026: "more informative logs ... (info, warn, alert) levels"): the line's level is one of the three
owner levels (levels.owner_level: INFO, WARN, ALERT). The owner line holds no internal ids, codes or Python reprs (an id
field, a None / [] value, a list repr, an exception's "[Errno 2]" prefix are left out or put in words); the stack and
the ids stay in the central record, whose ``ref`` the WARN / ALERT line shows ("ref 3f9a1c") so the two can be matched.
A value is never cut mid-word: a key=value value runs to the next key (before, an unquoted value stopped at its first
space: "reason dismissed:", "detail [Errno"), and a long value is shortened at a word boundary.
"""
from __future__ import annotations

import ast
import re

from shared.observability.levels import ALERT, INFO, owner_level

# The frequent events (live logs, 20 Oct) in plain words; {name} is filled from the message's key=value pairs.
PHRASES = {
    'monitor_build_slow': 'Ideas refresh took {total_s} s (target under 1 s)',
    # T-4316 (live 20 Nov: Logs warnings read only 'Http request'): the request row says which request and how it ended
    'http_request': 'A {method} request to {path} was answered {status} after {duration_ms} ms',
    # T-4029: a read of the market mood of every index that had to wait for the moods to be built again
    'mood_stocks_waited': 'Market mood: a read waited {waited_s} s for {built} of {asked} stock moods to be built',
    'mood_indices_waited':'Market mood: a read waited {waited_s} s for every index mood to be built again ({reason})',
    # T-4077: one slow database block, with what it waited on (sqlite_pool._note_slow)
    'sqlite_slow': 'Database {database} was slow: {caller} took {seconds} s ({waiting_s} s waiting for a free turn'
                   ' beside the other work of the service, a lock or the disk; write log {wal_mb} MB)',
    # T-4065: one line per cause, naming the sources it took out of that build
    'premarket_plan_sources_unavailable': 'Pre-market plan built without {sources}: {error}; the next read builds it'
                                          ' again',
    'side_store_migration': 'Database: side store migrated',
    'schema_bootstrap_started': 'Database: checking tables',
    'schema_bootstrap_completed': 'Database: tables ready',
    'ticker_scanner_starting': 'Scanner: starting', 'ticker_scanner_started': 'Scanner: running',
    # T-3476: the ai service's one state line per news turn (aiad.news.job.tick)
    'news_state': 'News: run {run}, {new} new of {stored} stories, {sources} feeds answered, briefing {briefing},'
                  ' next run in {next_in_s} s',
    # T-4051: the feeds of that run that did not answer, each named with its reason (aiad.news.job.failed_feeds_words)
    # T-4149: the count stands after the words, so one failing feed no longer reads "1 feeds did not answer"
    'news_feeds_not_answering': 'News: feeds that did not answer ({count}): {feeds}',
    'news_scheduler_starting': 'News: starting', 'news_scheduler_started': 'News: running',
    # T-3837: the company names stories are matched with, rebuilt from the instrument list (aiad.news.universe)
    'news_names_rebuilt': 'News: company names for matching stories rebuilt from the instrument list: {stocks} traded'
                          ' stocks, {names} names',
    'news_names_not_rebuilt': 'News: company names for matching stories could not be rebuilt ({error}); {held} is'
                              ' used and the next news run tries again',
    # T-1467: the error says which (a ConnectError / ReadTimeout is the network or the server, not the Kite login)
    'personal_positions_unavailable': 'Your Kite positions could not be read: {error}',
    'personal_positions_unavailable_recovered': 'Your Kite positions are read again ({failures} failed reads over {over_s} s)',
    'order_history_poll_failed_recovered': 'Order history poll works again ({failures} failures over {over_s} s)',
    'snapshot_failed': 'Option chain snapshot of {symbol} failed: {error}',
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
    # T-4131: the HTTP chain's request/answer line (shared.observability.http_chain.answer_line), a ready sentence
    'http_answer': '{line}',
    'backtest_gate_verdict': 'Gate {outcome} for {family} on {symbol}: {reason} ({mode})',   # T-3807: the policy hash stays central
    'desk_action': 'Ideas {action} on {symbol}',
    'ws_connected': 'Kite live feed connected',
    'backtest_gate_certify_started': 'Research: certification run started',
    'backtest_gate_certify': 'Research: certification run finished',
    'backtest_gate_cache_started': 'Research: gate cache build started',
    'backtest_gate_cache_written': 'Research: gate cache written',
    # Spec 16 (market data, infrastructure, Ideas monitoring): one line per state change, never per tick
    'ws_disconnected': 'Kite live feed {state}',
    'ws_stale': 'Kite live feed silent for {age_s} s (reconnecting)',
    # T-3864 / T-4075: a pause of the collector itself (never read as a silent feed); T-3856: the stream's key move
    'collector_stalled': 'Data collector paused for {seconds} s (its own pause, not a silent Kite feed: the feed stays'
                         ' connected)',
    'raw_capture_engine_key_moved': 'Live stream moved from {from_label} to {to_label} (another Kite key):'
                                    ' {connections} capture connections restart on their own key',
    'gap_refilled': 'Market data gap refilled: {refilled} of {symbols} symbols',
    'gap_backfilled': 'Market data gap refilled: {symbols} symbols',
    # T-4045: a one-minute feed break's minute, refilled once from Kite's settled candle
    'gap_minute_refilled': 'Market data minute {minute} refilled from Kite: {refilled} of {symbols} symbols',
    'gap_minute_refill_failed': 'Market data minute {minute} could not be refilled from Kite for {failed} of {symbols}'
                                ' symbols ({error}); it stays marked missing',
    'gap_minute_refill_capped': 'Market data: {cap} one-minute refills today already; later one-minute breaks'
                                ' (from {minute}) stay marked missing',
    # T-4232: an index spot with no ticks (or a 1-minute series behind its ticks), and the refill of its minutes
    'index_feed_incident': '{text} Refilled from Kite once it is current again.',
    'index_feed_refilled': '{label} refilled from Kite: {bars} minutes added ({start} to {end})',
    'index_feed_refill_failed': '{label} could not be refilled from Kite ({error}); {start} to {end} stay marked missing',
    'watch_subscription_changed': 'Live price watch changed: {added} added, {dropped} dropped ({watching} watched)',
    'tick_persist_failed': 'Market data could not be saved: {error}',
    'queue_overflow': 'Market data queue full: {dropped} ticks dropped (refill follows)',
    # T-2137: the queue was full, so ticks went to the disk spool instead (none lost); {spilled} counts since start
    'queue_spilled': 'Market data queue full: {spilled} ticks saved to disk instead (none lost)',
    'worker_failing': 'Service degraded: {worker} is failing',
    'worker_recovered': 'Service recovered: {worker} works again',
    'desk_monitoring': 'Ideas monitoring of {symbol}: {from_state} -> {to_state}',
    'alert_fired': 'Alert {kind} on {subject}',
    'monitoring_recovered': 'Ideas monitoring works again',
    # T-3807 (live 19 Nov 2026, Logs: 'Idea ws quote failed: ReadTimeout', 'News in play fetch failed: ReadTimeout'): a
    # failed read says what it was, why and what the app does meanwhile
    'idea_ws_quote_failed': 'Live option prices from the collector could not be read: {error}; Ideas keeps its last good'
                            ' price and asks again on its next pass',
    'idea_ws_quote_failed_recovered': 'Live option prices from the collector are read again ({failures} failed reads over'
                                      ' {over_s} s)',
    'news_in_play_fetch_failed': 'The "stock in the news" labels could not be refreshed: {error}; the cards keep their'
                                 ' last labels and the next refresh tries again',
    'news_sentiment_fetch_failed': 'The news-sentiment lines on the idea cards could not be refreshed: {error}; the cards'
                                   ' keep their last lines and the next refresh tries again',
    # T-3807: the faulty lines of 17 Nov, each saying what it means and what happens next
    'alert_not_raised': 'Alert {kind} on {on} not raised again ({reason})',
    'alert_news_context_fetch_failed': 'News check for an alert on {symbol}: the AI service gave no answer within'
                                       ' {wait_s} s: {error}; the alert shows "News not available" and is asked again'
                                       ' within {retry_min} min',
    'alert_news_context_run_failed': 'News checks of sent alerts stopped on an error; they run again on the next pass',
    'personal_tick_stream_resting': 'Live prices of your positions paused: {why}; trying again in {retry_s} s'
                                    ' (try {tries})',
    'personal_tick_stream_down': 'Live prices of your positions stopped: {error}; reconnecting by itself',
    'quiet_quotes_not_saved': 'Quotes held for the quiet market could not be saved to disk: {error}; they are still'
                              ' served from memory and the next quote read saves again',
    # T-3807: each service says it started, is ready and what each cycle or job did, in one line
    'startup_warm_done': 'Ready: {service} caches warmed in {seconds} s ({reads} reads)',
    'application_starting': 'Starting: broker service',
    'application_ready': 'Ready: broker service started',
    'kite_margins_read': 'Kite margins read ({status})',
    'kite_basket_margin': 'Kite margin of an order basket read ({status})',
    'kite_charges_legs': 'Kite charges of an order basket read ({status})',
    'engine_bars_unavailable': 'Live bars from the collector not available: {reason}; trying again in {retry_s} s',
    # T-4065: the collector's night rest said once (shared.collector_state), and one line per failed history read
    'collector_resting': 'The collector is at its night rest after the {session} session: nothing asks it until the'
                         ' morning start',
    'collector_rest_over': 'The collector was started again: its live bars are read again',
    'idea_history_failed': 'Price history of {instrument} ({interval} bars) could not be read: {error}; this pass'
                           ' skips it and the next pass reads it again',
    'batch_plan': 'Jobs: this pass ({cause}) runs {selected}',
    'batch_no_work': 'Jobs: nothing due in this pass ({cause}, {skipped} not due)',
    'batch_job_start': 'Job {job} started for {session} (attempt {attempt})',
    'batch_job_result': 'Job {job} for {session}: {status} in {duration_s} s',
    'batch_job_progress': 'Job {job} for {session} still running: {minutes} min so far of its {limit_min} min limit; {last}',
    'batch_job_failed': 'Job {job} for {session}: {status}, {plain_reason}',
    'batch_pass_finished': 'Jobs: pass finished ({cause}): {jobs} run, {failed} failed, in {duration_s} s',
}
# T-3807: what the owner does about an ALERT whose record names no owner_action of its own
DEFAULT_ACTIONS = {'batch_job_failed': 'look at the job on System > Health (tonight\'s jobs); it does not retry by itself'}
STAGE_WORDS = {'build': 'building the list', 'annotate': 'checking each idea', 'quote_feed': 'reading quotes',
               'render': 'preparing the page'}
# T-3865 / T-4038 (the plain line named only the top part, "building the list" in 66 of 79 slow refreshes, never what in it):
# the biggest step inside that part, in words, when it is most of it
SUB_STAGE_WORDS = {
    'build.other': 'work that is not timed step by step',
    'build.tracker': 'reading your positions', 'build.prepare': 'preparing the build', 'build.prepare.sweep': 'clearing lapsed ideas',
    'build.prepare.lapse_waiting': 'checking waiting ideas', 'build.prepare.alert_expiry': 'expiring old alerts',
    'build.prepare.service_alerts': 'checking service alerts', 'build.read': 'reading the ideas', 'build.read.ideas': 'reading the ideas',
    'build.read.links': 'reading trade links', 'build.read.active': 'reading your open positions',
    'build.read.pending': 'reading pending ideas', 'build.read.waiting': 'reading waiting ideas',
    'build.read.lapses': 'reading lapsed ideas', 'build.read.early_exit': 'checking early exits',
    'build.exit_values': 'valuing exits', 'build.liquidity_watch': 'watching liquidity', 'build.alert_snapshots': 'recording shown alerts',
    'build.held_quotes': 'reading held quotes', 'build.finish': 'finishing the list', 'build.finish.alert_stats': 'counting alerts',
    'build.finish.queue': 'ordering the list', 'build.finish.feed_rows': 'reading the alert feed',
    'build.finish.service_feed': 'reading service alerts', 'build.finish.stamp_ideas': 'stamping ideas',
    'build.finish.desk_action': "working out each idea's action", 'build.finish.held': 'reading held ideas',
    'build.finish.contracts': 'reading contracts', 'build.finish.book': 'reading the book',
    'build.finish.proven_types': 'reading idea types', 'build.finish.silenced': 'reading silenced alerts',
    'build.finish.result': 'assembling the answer', 'build.finish.version': 'versioning the answer'}
SUB_STAGE_SHARE = 0.5   # technical: a step is named when it is at least this share of its part
_EVENT = re.compile(r'^([a-z][a-z0-9_]+)(?:\s+(.*))?$', re.S)
# T-3807: a key=value value runs to the next " key=" (a quoted value loses its quotes)
_KEY = re.compile(r'(?:^|\s)([A-Za-z_][\w.]*)=')


# T-1502: extra fields are never cut silently. They all show while the line stays within TAIL_BUDGET characters; past
# that, the rest is counted ("+2 more"), and the fields that say what went wrong (KEEP) get the space first.
TAIL_BUDGET = 240
VALUE_MAX = 120
KEEP = ('error', 'exception', 'exc', 'reason', 'status', 'code', 'detail', 'why')

# T-3807: what the owner line leaves out (the central record keeps it): ids and references, the code-area tags
ID_KEY = re.compile(r'(?:^|_)(?:id|ids|ref|refs|uuid|digest|hash|key|pid|request_id|event_id|correlation_id)$', re.I)
QUIET_KEYS = frozenset({'component', 'log_component', 'owner_action', 'traceback', 'color_message'})
# Review 17 Nov: one cubic pattern took ~14 s on a 2,000-char value under the handler lock. Each test here is linear and
# only short values can be ids at all. A lower-case prefix ("pos:2540...", "desk:...") is an internal reference; an
# exchange prefix ("NFO:NIFTY2611725000CE") is a contract name and stays.
ID_MAX = 200
_HEX = re.compile(r'[0-9a-f]{12,}')
_PREFIXED = re.compile(r'[a-z]+:[\w:.-]+')
_SIX_DIGITS = re.compile(r'\d{6}')
_OBJECT_REPR = re.compile(r'<[\w.]+ object at 0x[0-9a-f]+>')
_CODE = re.compile(r'^(?:[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|[a-z]+(?:_[a-z]+)+)$')   # UPPER_CODE / lower_code: words
PHRASE_VALUE_MAX = 300   # a phrase's placeholder value (a long reason=) is shortened at a word boundary
LINE_MAX = 1000          # the whole owner line
ERROR_KEYS = frozenset({'error', 'error_class', 'error_type', 'exc_type', 'reason'})
# an exception's class as the owner reads it
ERROR_WORDS = {'ConnectError': 'could not connect', 'ConnectTimeout': 'connection timed out',
               'ReadTimeout': 'no answer in time', 'WriteTimeout': 'no answer in time',
               'PoolTimeout': 'too many reads at once', 'TimeoutError': 'timed out', 'TimeoutException': 'timed out',
               'ConnectionRefusedError': 'connection refused', 'ConnectionResetError': 'connection dropped',
               'RemoteProtocolError': 'connection dropped', 'ReadError': 'connection dropped',
               'JSONDecodeError': 'unreadable answer', 'FileNotFoundError': 'file missing',
               'PermissionError': 'no permission'}
EMPTY = frozenset({'', 'None', 'null', '[]', '{}', '()', 'set()', '-'})


def shorten(text: str, limit: int) -> str:
    """``text`` within ``limit`` characters, cut at a word boundary (never mid-word) with an ellipsis."""
    text = str(text)
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(' ')
    if space >= limit // 2:
        cut = cut[:space]
    return cut.rstrip(' ,;:(') + '…'


def is_id(text: str) -> bool:
    """An internal id or reference (long hex, a lower-case 'prefix:' reference with a long number, an object repr).
    Linear in the value's length; values over ID_MAX are never ids."""
    if len(text) > ID_MAX:
        return False
    if _HEX.fullmatch(text):
        return any(c.isdigit() for c in text)
    if _PREFIXED.fullmatch(text):
        return bool(_SIX_DIGITS.search(text))
    return bool(_OBJECT_REPR.fullmatch(text))


def plain_value(key: str, value) -> str | None:
    """The value as the owner reads it, or None when the owner line leaves it out (an id, an empty value)."""
    if key in QUIET_KEYS or ID_KEY.search(key):
        return None
    if isinstance(value, str) and value[:1] in ('[', '{', '(') and value[-1:] in (']', '}', ')'):
        try:
            value = ast.literal_eval(value)
        except Exception:   # noqa: BLE001 - review 17 Nov: {[1]: 2} raised TypeError; any failure keeps the text
            pass
    if value is None or (isinstance(value, (list, tuple, set, dict)) and not value):
        return None
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, dict):
        shown = ((str(k), plain_value(str(k), v)) for k, v in value.items())
        return ', '.join(f'{k} {v}' for k, v in shown if v is not None)
    if isinstance(value, (list, tuple, set)):
        return ', '.join(str(v) for v in value)
    text = str(value).strip()
    if text in EMPTY or is_id(text):
        return None
    if text in ('True', 'False'):
        return 'yes' if text == 'True' else 'no'
    if key.lower() in ERROR_KEYS and text in ERROR_WORDS:
        # the class name stays beside the words: jobs.retry_policy classifies a job's stderr tail by it
        return f'{ERROR_WORDS[text]} [{text}]'
    if _CODE.match(text):
        return text.replace('_', ' ').lower()
    return text


def _tail(pairs) -> str:
    """'a 1, b 2, +3 more' from (key, value) pairs, within TAIL_BUDGET; the KEEP keys win the space first."""
    items = []
    for k, v in pairs:
        v = plain_value(k, v)
        if v is None:
            continue
        items.append((k, f'{k.replace("_", " ")} {shorten(v, VALUE_MAX)}'))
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


def pairs_of(rest: str) -> dict:
    """``key=value`` pairs of a message tail; a value runs to the next `` key=`` (T-3807), quotes are removed."""
    rest = rest or ''
    marks = list(_KEY.finditer(rest))
    out = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(rest)
        value = rest[m.end():end].strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        out[m.group(1)] = value
    return out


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
    pairs = pairs_of(rest)
    # review 17 Nov ('kite_bulk_spread key=acct answered HTTP 429: out of the bulk history rotation' printed only "Kite
    # bulk spread"): an id key's value is its first word; the words after it are the line's own text and stay
    prose = []
    for key in [k for k, v in pairs.items() if ' ' in v and ID_KEY.search(k)]:
        pairs[key], more = pairs[key].split(' ', 1)
        prose.append(more.strip())
    said = f": {' '.join(prose)}" if prose else ''
    if name == 'monitor_build_slow' and pairs:   # owner 20 Oct: say which part of the Desk refresh was slow
        stages = {k: float(v) for k, v in pairs.items() if k not in ('total_s', 'view', 'segment') and '.' not in k
                  and re.fullmatch(r'[0-9.]+', v)}
        if stages:
            worst = max(stages, key=stages.get)
            inner = {k: float(v) for k, v in pairs.items() if k.startswith(worst + '.') and re.fullmatch(r'[0-9.]+', v)
                     and not any(o.startswith(k + '.') for o in pairs)}   # the leaf steps of that part only
            step = max(inner, key=inner.get) if inner else None
            mostly = (f", mostly {SUB_STAGE_WORDS.get(step, step.rsplit('.', 1)[-1].replace('_', ' '))} {inner[step]:.2f} s"
                      if step and stages[worst] > 0 and inner[step] >= SUB_STAGE_SHARE * stages[worst] else '')
            return (f"Ideas refresh took {pairs.get('total_s', '?')} s (target under 1 s); slowest part: "
                    f"{STAGE_WORDS.get(worst, worst.replace('_', ' '))} {stages[worst]:.2f} s{mostly}"), set()
    if name in PHRASES and PHRASES[name] == '{line}' and fields.get('line'):   # T-3417: a ready plain sentence
        return str(fields['line']), set(fields)
    if name in PHRASES:
        values = {**{k: _text(k, v) for k, v in fields.items()}, **{k: _text(k, v) for k, v in pairs.items()}}
        used = set(re.findall(r'{(\w+)}', PHRASES[name]))
        try:
            text = PHRASES[name].format(**values)
        except (KeyError, IndexError, ValueError):   # a value is missing: the phrase up to its first placeholder
            text = re.split(r'[:(]?\s*\{', PHRASES[name])[0].rstrip(' :(')
            used = set()
        nxt = next_steps(pairs, skip=used)
        extra = _tail((k, v) for k, v in pairs.items() if k not in used)
        return text + said + nxt + (f' ({extra})' if extra else ''), used & set(fields)
    if name and (m or event):
        nxt = next_steps(pairs)
        extra = _tail(pairs.items())
        tail = rest if not pairs and not nxt else ''
        if said or (nxt and not extra):
            return _words(name) + said + nxt + (f' ({extra})' if extra else ''), set()
        return (_words(name) + (f': {extra}' if extra else '') + nxt
                + (f' {tail}' if tail and not extra else '')), set()
    return message, set()


# Gate 17 Nov ("(next try s 3, kept last good positions, repeats counted until recovered)" is not a sentence): the
# retry state a line carries (shared.observability.incidents IncidentLog and its callers) as plain clauses after it
KEPT_WORDS = {'last_good_positions': 'the last good positions stay on screen'}
REPEAT_WORDS = {'counted_until_recovered': 'said once until it works again'}


def next_steps(values: dict, skip=()) -> str:
    """'; trying again in 3 s; the last good positions stay on screen; said once until it works again' from the
    retry keys of ``values`` (next_try_s, retry_s, kept, repeats), which are removed from it; '' when there are none."""
    out = []
    for key in ('next_try_s', 'retry_s', 'retry_in_s'):
        if key in values and key not in skip:
            value = plain_value(key, values.pop(key))
            if value:
                out.append(f'trying again in {value} s')
    if 'kept' in values and 'kept' not in skip:
        kept = str(values.pop('kept'))
        out.append(KEPT_WORDS.get(kept, f"kept: {kept.replace('_', ' ')}"))
    if 'repeats' in values and 'repeats' not in skip:
        repeats = str(values.pop('repeats'))
        out.append(REPEAT_WORDS.get(repeats, f"repeats {repeats.replace('_', ' ')}"))
    return ''.join(f'; {clause}' for clause in out)


def _text(key: str, value) -> str:
    """A phrase's value in words (an UPPER_CODE as lower words, a long one shortened at a word boundary); an empty or
    id value fills it as '-'."""
    plain = plain_value(key, value)
    return shorten(plain, PHRASE_VALUE_MAX) if plain is not None else '-'


# T-3807: the server process's own start / stop lines (uvicorn), in the same words for every service; None = not
# printed (a step the next line already says)
UVICORN_WORDS = (
    (re.compile(r'^Started server process \[\d+\]$'), 'Starting: server process started'),
    (re.compile(r'^Waiting for application startup\.?$'), None),
    (re.compile(r'^Application startup complete\.?$'), 'Ready: start-up finished'),
    (re.compile(r'^Uvicorn running on \S+?:(\d+)'), 'Ready: answering requests on port {0}'),
    (re.compile(r'^Shutting down$'), 'Stopping: shutting down'),
    (re.compile(r'^Waiting for application shutdown\.?$'), None),
    (re.compile(r'^Application shutdown complete\.?$'), 'Stopped: shutdown finished'),
    (re.compile(r'^Finished server process \[\d+\]$'), None),
)


def owner_line(rec: dict) -> tuple[str, str] | None:
    """(owner level, words) of one record (the dict the JSON handler builds); None = nothing to print."""
    fields = rec.get('fields') or {}
    level = owner_level(rec.get('level'), event=rec.get('event'), fields=fields)
    message = str(rec.get('message', ''))
    if str(rec.get('logger', '')).startswith('uvicorn'):
        for pattern, words in UVICORN_WORDS:
            hit = pattern.match(message.strip())
            if hit:
                return (level, words.format(*hit.groups())) if words else None
    words, used = _render(message, rec.get('event'), fields)
    rest = {k: v for k, v in fields.items() if k not in used}
    words += next_steps(rest)
    extra = _tail(rest.items())
    if extra:
        words += f' ({extra})'
    # review 17 Nov (B1): an exception's last line (type and redacted message) stays on the owner line; its stack is the
    # handler's to print where it matters (stack_tail)
    if rec.get('exc_type'):
        said = str(rec['exc_type']) + (f": {rec['exc_message']}" if rec.get('exc_message') else '')
        words += f' ({shorten(said, PHRASE_VALUE_MAX)})'
    action = fields.get('owner_action') or (DEFAULT_ACTIONS.get(rec.get('event') or '') if level == ALERT else None)
    if action:
        words = f"{words.rstrip('.')}. To do: {action}"
    return level, shorten(words, LINE_MAX)


STACK_LINES = 12


def exception_line(exc) -> str:
    """The last line of an exception, as Python prints it: 'Type: message' ('Type' alone without a message)."""
    text = str(exc).strip().splitlines()
    return text[-1] if text else ''


def stack_tail(traceback_text: str | None, lines: int = STACK_LINES) -> list[str]:
    """The last ``lines`` lines of a (redacted) traceback, indented, for the console under its owner line."""
    if not traceback_text:
        return []
    return ['    ' + t for t in str(traceback_text).rstrip().splitlines()[-lines:]]


def needs_stack(rec: dict, levelno: int) -> bool:
    """Review 17 Nov (B1): the stack tail is printed for a start-up failure, a uvicorn / ASGI error and CRITICAL (a
    service that cannot start must say why in docker logs, the central copy may never be sent)."""
    if not rec.get('exc_type'):
        return False
    text = f"{rec.get('event') or ''} {rec.get('message') or ''}".lower()
    return (levelno >= 50 or str(rec.get('logger', '')).startswith('uvicorn')
            or 'startup' in text or 'start-up' in text or 'lifespan' in text)


def safe_owner_line(rec: dict) -> tuple[str, str] | None:
    """``owner_line`` that never raises (review 17 Nov, S4): on any failure the plain message at its mapped level."""
    try:
        return owner_line(rec)
    except Exception:   # noqa: BLE001 - a formatter must never lose the line
        try:
            level = owner_level(rec.get('level'))
        except Exception:   # noqa: BLE001
            level = INFO
        return level, shorten(str(rec.get('message', '')), LINE_MAX)


def text_line(rec: dict) -> str:
    """One console line from the same dict the JSON handler builds: the owner level and one sentence (time and
    container: shown by Docker); a WARN / ALERT line ends with the central record's ref. '' = nothing to print."""
    line = safe_owner_line(rec)
    if line is None:
        return ''
    level, words = line
    ref = rec.get('ref')
    return f"{level:<5} {words}" + (f" (ref {ref})" if ref and level != INFO else '')
