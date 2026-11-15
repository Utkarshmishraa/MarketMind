"""Run an intelligence request: validate input, build evidence, ask a local model, validate output.

Local Qwen first. Claude and Codex CLIs are used only on a machine that opts in via AIAD_ANALYSIS_PROVIDERS; they
get the evidence only (never credentials) and every answer names its provider. The result is always advisory and
always says how it was validated. If no valid answer is produced within the bounded attempts, the
result is `unavailable` with the reasons; a failed answer is never returned as if it were good.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import ValidationError

from aiad.core.chat import decide_model
from aiad.core.router import PrivacyMode, Risk, TaskProfile
from aiad.core.staging import think_options, thinking_available
from aiad.core.trials import run_trial
from aiad.hardware.detector import HardwareSnapshot, snapshot
from aiad.hardware.planner import max_model_weight_for_gguf_probe, should_probe_gguf
from aiad.intelligence import assessment, library, market, pullback, pullback_prompts, pullback_verdict, text, trade_desk
from aiad.knowledge import store as knowledge
from aiad.intelligence.contracts import (
    IntelligenceRequest,
    IntelligenceResult,
    ModelExecution,
    Usage,
    Validation,
    ValidationCheck,
)
from aiad.intelligence.safety import (
    ContextRejected,
    check_context,
    describe_violation,
    withheld_reason,
)
from aiad.models.registry import build_registry
from aiad.providers import cli_agents
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, RUNTIME_DOWN, discover

SUPPORTED = {(market.DOMAIN, market.TASK_EXPLAIN), (text.DOMAIN, text.TASK_GENERATE),
             (trade_desk.DOMAIN, trade_desk.TASK_ANSWER), (pullback.DOMAIN, pullback.TASK)}
DEFAULT_FAST_ATTEMPTS = 2
DEFAULT_THINK_ATTEMPTS = 1


def _rejected(req: IntelligenceRequest, why: str) -> IntelligenceResult:
    return IntelligenceResult(
        request_id=req.request_id, domain=req.domain, task=req.task, status="rejected",
        warnings=[why], validation=Validation(passed=False, checks=[
            ValidationCheck(name="input_accepted", passed=False, detail=why)]),
    )


def _freshness(constraints: dict[str, Any]) -> float:
    raw = constraints.get("freshness_seconds", market.DEFAULT_FRESHNESS_SECONDS)
    try:
        return min(3600.0, max(1.0, float(raw)))
    except (TypeError, ValueError):
        return market.DEFAULT_FRESHNESS_SECONDS


def run_intelligence(req: IntelligenceRequest, conn: sqlite3.Connection, **kw: Any) -> IntelligenceResult:
    """Run a capability; `market/explain_decision` results also carry an explicit assessment (T-128)."""
    result = _run_intelligence(req, conn, **kw)
    if (req.domain, req.task) == (market.DOMAIN, market.TASK_EXPLAIN):
        result.assessment = assessment.assess(result.model_dump(mode="json"), req.context)
    return result


def _run_intelligence(
    req: IntelligenceRequest,
    conn: sqlite3.Connection,
    *,
    now: datetime | None = None,
    max_attempts: int = DEFAULT_FAST_ATTEMPTS,
    think_attempts: int = DEFAULT_THINK_ATTEMPTS,
    endpoint: str = DEFAULT_ENDPOINT,
    transport: httpx.BaseTransport | None = None,
    snap: HardwareSnapshot | None = None,
    providers: list[str] | None = None,
    **run_kw: Any,
) -> IntelligenceResult:
    if (req.domain, req.task) not in SUPPORTED:
        known = ", ".join(f"{d}/{t}" for d, t in sorted(SUPPORTED))
        return _rejected(req, f"unsupported domain/task {req.domain}/{req.task}; supported: {known}")
    if req.domain == text.DOMAIN:
        return _run_text(req, conn, max_attempts=max_attempts, endpoint=endpoint, transport=transport,
                         snap=snap, providers=providers, **run_kw)
    if (req.domain, req.task) == (trade_desk.DOMAIN, trade_desk.TASK_ANSWER):
        return _run_desk(req, conn, now=now, max_attempts=max_attempts, endpoint=endpoint, transport=transport,
                         snap=snap, providers=providers, **run_kw)
    if (req.domain, req.task) == (pullback.DOMAIN, pullback.TASK):
        return _run_pullback(req, conn, now=now, max_attempts=max_attempts, endpoint=endpoint, transport=transport, snap=snap,
                             providers=providers, **run_kw)
    try:
        check_context(req.context)
        ctx = market.DecisionContext.model_validate(req.context)
    except ContextRejected as exc:
        return _rejected(req, str(exc))
    except ValidationError as exc:
        first = exc.errors()[0]
        return _rejected(req, "context is not a valid decision: " + ".".join(str(p) for p in first["loc"]) + ": " + first["msg"])

    when = now or datetime.now(UTC)
    evidence, quality = market.build_evidence(ctx, when, _freshness(req.constraints))
    base = IntelligenceResult(
        request_id=req.request_id, domain=req.domain, task=req.task, status="unavailable",
        data_quality=quality,
    )
    if quality["level"] != "LIVE_FRESH":
        base.warnings.append(f"Data quality is {quality['level']}: " + "; ".join(quality["reasons"][:4]))

    order = providers or cli_agents.provider_order()
    before, after = _split(order)
    prompt = market.build_prompt(evidence)

    guard: dict[str, Any] = {"hits": []}   # forbidden-content hits of the latest answer (any provider)

    def give_up() -> IntelligenceResult:
        _mark_withheld(base, guard["hits"])
        return base

    def check_market(answer: str):
        outcome = market.validate(text.clean(answer), evidence, quality)
        guard["hits"] = text.violations(outcome.checks)
        return (outcome.output if not outcome.errors else None), outcome.checks, outcome.errors

    def finish_market(output: dict, checks) -> IntelligenceResult:
        base.status = "ok"
        base.result = output
        base.provider = next((c.provider for c in checks if c.provider), None)
        base.evidence_refs = market.evidence_refs(output)
        base.uncertainty = output.get("uncertainty") or None
        base.missing_information = output.get("missing_information", [])
        base.validation = Validation(passed=True, checks=checks)
        return base

    won = _cloud_chain(base, before, prompt + "\n\nReturn the JSON object only.", check_market)
    if won:
        return finish_market(*won)
    if "local" not in order:
        base.warnings.append("analysis unavailable: no configured provider answered")
        return give_up()

    snap = snap or snapshot()
    models = _local_models(base, endpoint, transport, snap)
    decision = decide_model(
        None,
        TaskProfile(category=market.CATEGORY_EXPLAIN, risk=Risk.LOW, validation_available=True,
                    privacy_mode=PrivacyMode.LOCAL_ONLY),
        models, snap, conn,
    )
    if decision.action != "run_local" or decision.model_id is None:
        base.warnings.append("local analysis unavailable: " + decision.reason)
        won = _cloud_chain(base, after, prompt + "\n\nReturn the JSON object only.", check_market)
        return finish_market(*won) if won else give_up()

    think_ok = False
    if think_attempts > 0:
        think_ok, why = thinking_available(models, decision.model_id, snap)
        if not think_ok:
            base.warnings.append(f"deeper reasoning was not available: {why}")

    last: dict[str, market.Outcome] = {}

    def validate(answer: str) -> list[str]:
        outcome = market.validate(answer, evidence, quality)
        guard["hits"] = text.violations(outcome.checks)
        checks = _label_checks(outcome.checks, "local")
        last["outcome"] = market.Outcome(outcome.output, checks, outcome.errors)
        return outcome.errors

    def options(n: int) -> dict[str, Any]:
        return think_options(len(prompt)) if think_ok and n > max_attempts else {}

    trial = run_trial(
        conn, prompt, validate, category=market.CATEGORY_EXPLAIN,
        validator_name="market-explain-grounded", attempt_options=options,
        max_attempts=max_attempts + (think_attempts if think_ok else 0), max_tokens=900,
        timeout=300.0, model=decision.model_id, json_mode=True, endpoint=endpoint,
        transport=transport, snap=snap,
        repair_builder=lambda errors: text.repair_prompt(
            prompt, errors, guard["hits"], tail="Return the complete corrected JSON object only."), **run_kw,
    )

    usage = Usage(attempts=len(trial.attempts))
    path: list[ModelExecution] = []
    for i, a in enumerate(trial.attempts, 1):
        path.append(ModelExecution(
            model_id=a.model_id or decision.model_id, mode="think" if think_ok and i > max_attempts else "fast",
            outcome=a.outcome, failure_type=a.failure_type.value if a.failure_type else None,
        ))
        if a.result:
            usage.prompt_tokens += a.result.prompt_tokens or 0
            usage.completion_tokens += a.result.completion_tokens or 0
            usage.seconds += a.result.total_seconds or 0.0
    usage.seconds = round(usage.seconds, 1)
    base.model_path = base.model_path + path
    base.usage.attempts += usage.attempts
    base.usage.prompt_tokens += usage.prompt_tokens
    base.usage.completion_tokens += usage.completion_tokens
    base.usage.seconds = round(base.usage.seconds + usage.seconds, 1)

    outcome = last.get("outcome")
    if trial.passed and outcome is not None and outcome.output is not None:
        return finish_market(outcome.output, outcome.checks)
    base.validation = Validation(passed=False, checks=outcome.checks if outcome else [])
    reasons = trial.final_errors or (outcome.errors if outcome else [])
    base.warnings.append("analysis unavailable: " + "; ".join(reasons[:3]))
    won = _cloud_chain(base, after, prompt + "\n\nReturn the JSON object only.", check_market)
    return finish_market(*won) if won else give_up()


def _run_text(
    req: IntelligenceRequest,
    conn: sqlite3.Connection,
    *,
    max_attempts: int,
    endpoint: str,
    transport: httpx.BaseTransport | None,
    snap: HardwareSnapshot | None,
    providers: list[str] | None = None,
    ctx_override: text.TextContext | None = None,
    extra_check=None,
    **run_kw: Any,
) -> IntelligenceResult:
    """`text/generate`: the host's own instructions, AIAD's model choice and output validation.
    `ctx_override` + `extra_check` let another capability (trade desk) reuse this path with its own prompt and
    an additional answer check (grounding); the context is then validated by the caller."""
    if ctx_override is not None:
        ctx = ctx_override
    else:
        try:
            check_context(req.context)
            ctx = text.TextContext.model_validate(req.context)
        except ContextRejected as exc:
            return _rejected(req, str(exc))
        except ValidationError as exc:
            first = exc.errors()[0]
            return _rejected(req, "context is not a valid text request: " + ".".join(str(p) for p in first["loc"]) + ": " + first["msg"])

    guard: dict[str, Any] = {"hits": []}   # forbidden-content hits of the latest answer (any provider)

    def checked(answer: str):
        output, checks, errors = text.validate(answer, ctx)
        guard["hits"] = text.violations(checks)
        if not errors and extra_check is not None and output is not None:
            # one check or a list (trade desk: T-1292); a JSON answer is handed over as JSON (pullback read)
            more_checks, more = extra_check(output["text"] if "text" in output else json.dumps(output.get("json")))
            checks = [*checks, *(more_checks if isinstance(more_checks, list) else [more_checks])]
            if more:
                return None, checks, more
        return output, checks, errors

    base = IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="unavailable",
                              data_quality={"purpose": ctx.purpose})
    order = providers or cli_agents.provider_order()
    before, after = _split(order)
    prompt = text.build_prompt(ctx)

    def check_text(answer: str):
        return checked(answer)

    def finish_text(output: dict, checks) -> IntelligenceResult:
        base.status = "ok"
        base.result = output
        base.provider = next((c.provider for c in checks if c.provider), None)
        base.validation = Validation(passed=True, checks=checks)
        return base

    def give_up() -> IntelligenceResult:
        _mark_withheld(base, guard["hits"])
        return base

    won = _cloud_chain(base, before, prompt, check_text)
    if won:
        return finish_text(*won)
    if "local" not in order:
        base.warnings.append("generation unavailable: no configured provider answered")
        return give_up()
    snap = snap or snapshot()
    models = _local_models(base, endpoint, transport, snap)
    decision = decide_model(
        None,
        TaskProfile(category=text.CATEGORY, risk=Risk.LOW, validation_available=True,
                    privacy_mode=PrivacyMode.LOCAL_ONLY),
        models, snap, conn,
    )
    if decision.action != "run_local" or decision.model_id is None:
        base.warnings.append("generation unavailable: " + decision.reason)
        won = _cloud_chain(base, after, prompt, check_text)
        return finish_text(*won) if won else give_up()

    last: dict[str, Any] = {}

    def validate(answer: str) -> list[str]:
        output, checks, errors = checked(answer)
        checks = _label_checks(checks, "local")
        last.update(output=output, checks=checks)
        return errors

    trial = run_trial(
        conn, prompt, validate, category=text.CATEGORY, validator_name="text-generate",
        max_attempts=max_attempts, max_tokens=ctx.max_tokens, timeout=180.0, model=decision.model_id,
        json_mode=ctx.format == "json", endpoint=endpoint, transport=transport, snap=snap,
        repair_builder=lambda errors: text.repair_prompt(prompt, errors, guard["hits"]), **run_kw,
    )
    usage = Usage(attempts=len(trial.attempts))
    for a in trial.attempts:
        base.model_path.append(ModelExecution(model_id=a.model_id or decision.model_id, mode="fast",
                                              outcome=a.outcome,
                                              failure_type=a.failure_type.value if a.failure_type else None))
        if a.result:
            usage.prompt_tokens += a.result.prompt_tokens or 0
            usage.completion_tokens += a.result.completion_tokens or 0
            usage.seconds += a.result.total_seconds or 0.0
    base.usage.attempts += usage.attempts
    base.usage.prompt_tokens += usage.prompt_tokens
    base.usage.completion_tokens += usage.completion_tokens
    base.usage.seconds = round(base.usage.seconds + usage.seconds, 1)
    if trial.passed and last.get("output") is not None:
        return finish_text(last["output"], last.get("checks", []))
    base.validation = Validation(passed=False, checks=last.get("checks", []))
    base.warnings.append("generation unavailable: " + "; ".join((trial.final_errors or [])[:3]))
    won = _cloud_chain(base, after, prompt, check_text)
    return finish_text(*won) if won else give_up()


def _local_models(base: IntelligenceResult, endpoint: str, transport: httpx.BaseTransport | None,
                  snap: HardwareSnapshot) -> list:
    """The local model registry for one answer. T-2883 (live 5 Nov 2026: Ollama was stopped all session and every
    Desk AI note showed "no installed local model ... LOCAL_ONLY forbids cloud escalation"): when the model runtime
    did not answer its inventory read, ``data_quality['runtime']`` says RUNTIME_DOWN, so a caller can tell "the AI is
    off" from "no model fits" without reading the warning text."""
    found = discover(endpoint, transport=transport, include_gguf=should_probe_gguf(snap),
                     max_model_weight_bytes=max_model_weight_for_gguf_probe(snap))
    if found.status != "ok":
        base.data_quality["runtime"] = RUNTIME_DOWN
    return build_registry(found)


def _mark_withheld(base: IntelligenceResult, hits: list[str]) -> None:
    """The output guard rejected the last answer: say so in plain words, with the provider and the attempt path,
    instead of a bare 'validation failure'. The answer itself is never returned."""
    if not hits:
        return
    rule, phrase = describe_violation(hits[0])
    failed = [m for m in base.model_path if m.failure_type == "VALIDATION_FAILURE"]
    last = failed[-1] if failed else (base.model_path[-1] if base.model_path else None)
    base.withheld = {
        "reason": withheld_reason(hits),
        "rule": rule,
        "phrase": phrase,
        "provider": f"{last.model_id} ({last.location})" if last else None,
        "attempts": [f"{m.model_id} ({m.location}): {m.outcome}" + (f" — {m.failure_type}" if m.failure_type else "")
                     for m in base.model_path],
    }
    base.warnings.insert(0, base.withheld["reason"])


def _desk_inputs(req: IntelligenceRequest, search: library.Search | None, now: datetime | None):
    """(context, text context, sources, retrieval) of a `market/answer_question` request, or (rejection, None, ...)."""
    try:
        check_context(req.context)
        ctx = trade_desk.DeskContext.model_validate(req.context)
    except ContextRejected as exc:
        return _rejected(req, str(exc)), None, [], {}
    except ValidationError as exc:
        first = exc.errors()[0]
        return (_rejected(req, "context is not a valid question: " + ".".join(str(p) for p in first["loc"]) + ": "
                          + first["msg"]), None, [], {})
    # T-2143: related library documents (news, notes) for the row's stock, sent as a labelled section; the figures in
    # them count as evidence for the grounding check because they were sent
    library_rows, sources, retrieval = library.retrieve(ctx.evidence, search or knowledge.search_knowledge, now or datetime.now(UTC),
                                                        history=library.asks_for_history(ctx.question))
    if library_rows:
        ctx = trade_desk.DeskContext(question=ctx.question,
                                     evidence={**ctx.evidence, "library_note": library.NOTE, "library": library_rows})
    # T-2179: every BUY / SELL side in the evidence (AIAD's own gather or MIA's) is shown in the words the output guard
    # accepts, as for the explanation (T-2177); the guard is unchanged
    ctx = trade_desk.DeskContext(question=ctx.question, evidence=market.neutral_sides(ctx.evidence))
    # T-500 / E-06: build_prompt keeps the prompt within trade_desk.PROMPT_CHARS by whole evidence sections; a character
    # cut here ended the evidence JSON mid-object and dropped the user's own trades first (rehearsal 9 Oct)
    text_ctx = text.TextContext(purpose="trade_desk", prompt=trade_desk.build_prompt(ctx), max_tokens=700)
    return ctx, text_ctx, sources, retrieval


def desk_problems(answer: str, ctx: trade_desk.DeskContext, text_ctx: text.TextContext, *,
                  whole: bool = True) -> list[str]:
    """The answer checks of `market/answer_question` on any text (the whole answer, or T-2458: one sentence): the
    output validator (non-empty, the one wording guard) and the desk checks (figures, stops, card state). [] = passes."""
    output, _checks, errors = text.validate(answer, text_ctx)
    if errors or output is None:
        return errors or ["the answer is empty"]
    _more_checks, more = trade_desk.answer_checks(output.get("text", ""), ctx, whole=whole)
    return list(more)


def _run_desk(req: IntelligenceRequest, conn: sqlite3.Connection, *, search: library.Search | None = None,
              now: datetime | None = None, **kw: Any) -> IntelligenceResult:
    """`market/answer_question` (T-178): a question about MIA's trades, answered only from the evidence sent."""
    ctx, text_ctx, sources, retrieval = _desk_inputs(req, search, now)
    if text_ctx is None:
        return ctx
    out = _run_text(req, conn, ctx_override=text_ctx, extra_check=lambda answer: trade_desk.answer_checks(answer, ctx), **kw)
    if isinstance(out.result, dict) and isinstance(out.result.get("text"), str):   # rehearsal 9 Oct: no raw field names
        out.result = {**out.result, "text": trade_desk.plain_field_names(out.result["text"])}
    out.sources, out.retrieval = sources, retrieval
    return out


def _run_pullback(req: IntelligenceRequest, conn: sqlite3.Connection, *, search: library.Search | None = None,
                  now: datetime | None = None, prompt_version: str | None = None, **kw: Any) -> IntelligenceResult:
    """`market/pullback_read` (owner 7 Nov 2026): the rule facts in, a checked read out. Same model choice, provider order
    and wording guard as every text answer; pullback.answer_checks adds the citation rules. T-3623: stored news about the
    underlying (the knowledge library, the fixed source list) is one more fact the model may cite. The prompt is the version
    in use (pullback_prompts.current); ``prompt_version`` names another only for the test-set run (pullback_eval)."""
    try:
        check_context(req.context)
        ctx = pullback.PullbackContext.model_validate(req.context)
    except ContextRejected as exc:
        return _rejected(req, str(exc))
    except ValidationError as exc:
        first = exc.errors()[0]
        return _rejected(req, "context is not a valid read: " + ".".join(str(p) for p in first["loc"]) + ": " + first["msg"])
    if ctx.underlying and ctx.news is None:
        ctx = ctx.model_copy(update={"news": pullback_verdict.news_fact(ctx.underlying, search or knowledge.search_knowledge,
                                                                        now or datetime.now(UTC))})
    spec = pullback_prompts.spec(prompt_version or pullback_prompts.current(conn))
    return _run_text(req, conn, ctx_override=pullback.text_context(ctx, spec),
                     extra_check=lambda answer: pullback.answer_checks(answer, ctx), **kw)


# ---- provider order: local Qwen and, where a machine allows it, the Claude/Codex command-line tools ----

def _split(order: list[str]) -> tuple[list[str], list[str]]:
    """Cloud providers tried before local, and those tried after local fails."""
    if "local" not in order:
        return [p for p in order if p != "local"], []
    i = order.index("local")
    return order[:i], order[i + 1:]


def _cloud_chain(base: IntelligenceResult, names: list[str], prompt: str, check):
    """Ask each cloud provider in turn; the first validated answer wins. Every attempt is recorded."""
    for name in names:
        answer = cli_agents.ask(name, prompt)
        base.usage.attempts += 1
        base.usage.seconds = round(base.usage.seconds + answer.seconds, 1)
        if answer.text is None:
            base.model_path.append(ModelExecution(model_id=f"{name}-cli", mode="fast", location="cloud",
                                                  outcome="error", failure_type=answer.failure))
            base.warnings.append(f"{name}: {answer.failure} ({answer.detail})")
            continue
        output, checks, errors = check(answer.text)
        checks = _label_checks(checks, name)
        if output is not None:
            base.model_path.append(ModelExecution(model_id=f"{name}-cli", mode="fast", location="cloud", outcome="pass"))
            return output, checks
        base.model_path.append(ModelExecution(model_id=f"{name}-cli", mode="fast", location="cloud",
                                              outcome="fail", failure_type="VALIDATION_FAILURE"))
        base.validation = Validation(passed=False, checks=checks)
        base.warnings.append(f"{name}: answer failed validation ({'; '.join(errors[:2])})")
    return None


def _label_checks(checks: list[ValidationCheck], provider: str) -> list[ValidationCheck]:
    """Keep each result's validation evidence tied to the provider whose answer was checked."""
    return [check.model_copy(update={"provider": provider}) for check in checks]


def stream_desk(req: IntelligenceRequest, conn: sqlite3.Connection, *, search: library.Search | None = None,
                now: datetime | None = None, endpoint: str = DEFAULT_ENDPOINT,
                transport: httpx.BaseTransport | None = None, snap: HardwareSnapshot | None = None):
    """T-2458: `market/answer_question` with the local model's reply streamed. Yields ("inputs", (ctx, text_ctx)) once
    (what each sentence is checked against: desk_problems), ("model", id), ("token", text) pieces, then ("result",
    IntelligenceResult). The model is chosen as _run_text chooses it (decide_model) and the run goes through the one
    gate and observation record (core.local_run.run_task_stream); the whole reply is still validated for the record.
    Local only: a machine whose provider order does not start with local gets None (the caller uses the job path)."""
    from aiad.core.local_run import run_task_stream
    if (cli_agents.provider_order() or ["local"])[0] != "local":
        yield "result", None
        return
    ctx, text_ctx, sources, retrieval = _desk_inputs(req, search, now)
    if text_ctx is None:
        yield "result", ctx
        return
    yield "inputs", (ctx, text_ctx)
    base = IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="unavailable",
                              data_quality={"purpose": text_ctx.purpose})
    base.sources, base.retrieval = sources, retrieval
    snap = snap or snapshot()
    models = build_registry(discover(endpoint, transport=transport, include_gguf=should_probe_gguf(snap),
                                     max_model_weight_bytes=max_model_weight_for_gguf_probe(snap)))
    decision = decide_model(None, TaskProfile(category=text.CATEGORY, risk=Risk.LOW, validation_available=True,
                                              privacy_mode=PrivacyMode.LOCAL_ONLY), models, snap, conn)
    if decision.action != "run_local" or decision.model_id is None:
        yield "result", None   # no local model now: the job path decides again (cloud after local, or unavailable)
        return
    yield "model", decision.model_id   # T-2458: the provider label can be shown before the reply ends
    report = None
    run = run_task_stream(text.build_prompt(text_ctx), conn, category=text.CATEGORY, model=decision.model_id,
                          validator=lambda answer: not desk_problems(answer, ctx, text_ctx),
                          validator_name="text-generate", max_tokens=text_ctx.max_tokens, timeout=180.0,
                          endpoint=endpoint, transport=transport, snap=snap)
    try:
        for kind, value in run:
            if kind == "token":
                yield "token", value
            else:
                report = value
    finally:
        run.close()   # a caller that stopped (a withheld sentence) closes the model request; the record says so
    base.model_path.append(ModelExecution(model_id=report.model_id or decision.model_id, mode="fast",
                                          outcome=report.outcome,
                                          failure_type=report.failure_type.value if report.failure_type else None))
    if report.result is not None:
        base.usage.attempts = 1
        base.usage.prompt_tokens = report.result.prompt_tokens or 0
        base.usage.completion_tokens = report.result.completion_tokens or 0
        base.usage.seconds = round(report.result.total_seconds or 0.0, 1)
    if report.outcome == "pass" and report.result is not None:
        base.status, base.provider = "ok", "local"
        base.result = {"text": trade_desk.plain_field_names(text.clean(report.result.content))}
    else:
        base.warnings.append("generation unavailable: " + (report.message or report.outcome))
    yield "result", base
