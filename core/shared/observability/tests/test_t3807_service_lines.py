"""T-3807 slice 2: each service says it started, is ready and what each cycle or job did, in one plain line. The
fixtures are the live lines of 17 Nov 2026 (docker logs of broker, trades, ideas, jobs) as records."""
from shared.observability.console_text import text_line


def _line(level, event, **fields):
    return text_line({"level": level, "message": event, "event": event, "fields": fields})


def test_start_and_ready_lines():
    # was: 'Startup warm done (service trades, state warm, seconds 2.8, reads 4, not warmed [], required not warmed [])'
    assert _line("INFO", "startup_warm_done", service="trades", state="warm", seconds=2.8, reads=4, not_warmed=[],
                 required_not_warmed=[]) == "INFO  Ready: trades caches warmed in 2.8 s (4 reads) (state warm)"
    # was: 'Application ready (schemas {'wealth': True, ...}, routes registered True, component STARTUP, log component None)'
    assert _line("INFO", "application_ready", schemas={"wealth": True, "rag": True}, routes_registered=True,
                 component="STARTUP", log_component=None) == \
        "INFO  Ready: broker service started (schemas wealth yes, rag yes, routes registered yes)"


def test_per_call_reads_read_as_one_sentence_the_repeat_gate_then_counts():
    assert text_line({"level": "INFO", "message": "kite_margins_read status=OK"}) == "INFO  Kite margins read (OK)"
    assert text_line({"level": "WARNING", "message": "kite_basket_margin status=SESSION_INVALID"}) == \
        "WARN  Kite margin of an order basket read (session invalid)"
    assert text_line({"level": "INFO", "message": "engine_bars_unavailable reason=ConnectTimeout retry_s=20"}) == \
        "INFO  Live bars from the collector not available: connection timed out [ConnectTimeout]; trying again in 20 s"


def test_a_job_is_one_start_and_one_result_line_and_a_pass_one_summary():
    assert _line("INFO", "batch_job_start", job="chain_summary", session="2026-11-16", attempt=1) == \
        "INFO  Job chain summary started for 2026-11-16 (attempt 1)"
    # was: '... status SUCCESS, attempts 1, exit code 0, reason None, failure class None, next attempt at None,
    # stopped False, retry status None, duration s 0.7)'
    line = _line("INFO", "batch_job_result", job="chain_summary", session="2026-11-16", status="SUCCESS", attempts=1,
                 exit_code=0, reason=None, failure_class=None, next_attempt_at=None, stopped=False, retry_status=None,
                 duration_s=0.7)
    assert line.startswith("INFO  Job chain summary for 2026-11-16: SUCCESS in 0.7 s (")
    assert "None" not in line and "False" not in line
    assert _line("INFO", "batch_pass_finished", cause="startup", jobs=1, failed=0, duration_s=0.8) == \
        "INFO  Jobs: pass finished (startup): 1 run, 0 failed, in 0.8 s"


def test_a_job_that_failed_past_its_window_is_an_alert_that_says_what_to_do():
    line = _line("ERROR", "batch_job_failed", severity="INCIDENT", job="mood_history", session="2026-11-16",
                 status="FAILED", plain_reason="the market data service did not answer")
    assert line.startswith("ALERT Job mood history for 2026-11-16: FAILED, the market data service did not answer")
    assert "To do: look at the job on System > Health" in line
    soft = _line("WARNING", "batch_job_failed", severity="WARNING", job="mood_history", session="2026-11-16",
                 status="FAILED", plain_reason="waits for the market data service")
    assert soft.startswith("WARN  ") and "To do" not in soft
