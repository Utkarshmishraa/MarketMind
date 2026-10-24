"""ai-router CLI. Thin client over the same core functions the API uses."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

import typer
import uvicorn

from aiad.core.doctor import DoctorReport, run_doctor
from aiad.core.local_run import RunReport, run_health, run_task
from aiad.hardware.sampler import GpuPeakSampler
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT
from aiad.security.redact import redact
from aiad.storage.db import connect, default_data_dir, migrate
from aiad.storage.observations import summary

app = typer.Typer(no_args_is_help=True, add_completion=False)
GB = 1024**3


def _gb(n: int | None) -> str:
    return "unknown" if n is None else f"{n / GB:.1f} GB"


def format_report(r: DoctorReport) -> str:
    hw = r.hardware
    lines = [
        f"Environment : {hw.environment} (inference location: {hw.inference_location})",
        (
            f"CPU         : {hw.cpu.model or 'unknown'} "
            f"({hw.cpu.physical_cores}c/{hw.cpu.logical_cores}t, load {hw.cpu.utilization_percent}%)"
        ),
        f"RAM         : {_gb(hw.ram.available)} free / {_gb(hw.ram.total)}",
    ]
    for g in hw.gpus:
        lines.append(
            f"GPU {g.index}      : {g.name} - VRAM {_gb(g.vram_free)} free / {_gb(g.vram_total)}"
            f", CUDA driver {g.cuda_driver_version or 'unknown'}"
        )
    if not hw.gpus:
        lines.append("GPU         : none detected")
    o = r.ollama
    lines.append(f"Ollama      : {o.status}" + (f" v{o.version}" if o.version else ""))
    for m in r.models:
        flag = " [resident]" if m.resident else ""
        lines.append(
            f"  - {m.id}  {m.parameter_size or '?'} {m.quantization or '?'} {_gb(m.size_bytes)}"
            f"  caps(declared)={','.join(m.declared_capabilities)}{flag}"
        )
    for w in r.warnings:
        lines.append(f"WARNING: {w}")
    return redact("\n".join(lines))


@app.command()
def doctor(endpoint: str = DEFAULT_ENDPOINT) -> None:
    """Read-only report on hardware, Ollama and installed models."""
    report = run_doctor(endpoint)
    typer.echo(format_report(report))
    raise typer.Exit(0 if report.healthy else 1)


@app.command()
def models(endpoint: str = DEFAULT_ENDPOINT) -> None:
    """List installed models and declared (not verified) capabilities."""
    report = run_doctor(endpoint)
    for m in report.models:
        typer.echo(f"{m.id}\t{','.join(m.declared_capabilities)}\tverified={m.verified_capabilities}")


def _db():
    conn = connect(default_data_dir() / "aiad.sqlite3")
    migrate(conn)
    return conn


def format_run(r: RunReport) -> str:
    lines = []
    if r.model_id:
        lines.append(f"Model   : {r.model_id}")
    if r.plan:
        lines.append(f"Plan    : {r.plan.strategy} ({'; '.join(r.plan.reasons)})")
    if r.result:
        t = r.result
        tps = f"{t.tokens_per_second:.1f} tok/s" if t.tokens_per_second else "tok/s unknown"
        lines.append(
            f"Usage   : {t.prompt_tokens} in / {t.completion_tokens} out, {tps}, "
            f"{t.total_seconds or 0:.1f}s total ({t.load_seconds or 0:.1f}s load)"
        )
    check = f" [{r.validator}]" if r.validator else " [not validated]"
    lines.append(f"Outcome : {r.outcome}{check}" + (f" ({r.failure_type})" if r.failure_type else ""))
    if r.message:
        lines.append(f"Note    : {r.message}")
    if r.observation_id:
        lines.append(f"Recorded: observation #{r.observation_id}")
    if r.result:
        lines.append("--- output ---")
        lines.append(r.result.content)
    return redact(chr(10).join(lines))


@app.command()
def health(model: str = typer.Option(None, help="Installed model tag; default: resident Qwen")) -> None:
    """Bounded local health trial (JSON-shape validated). Records an observation. No cloud."""
    report = run_health(_db(), model=model, sampler=GpuPeakSampler)
    typer.echo(format_run(report))
    raise typer.Exit(0 if report.outcome == "pass" else 1)


@app.command()
def local(
    prompt: str,
    model: str = typer.Option(None, help="Installed model tag; default: resident Qwen"),
    max_tokens: int = 512,
) -> None:
    """Run one prompt on a local model through the resource planner. No cloud fallback."""
    report = run_task(prompt, _db(), model=model, max_tokens=max_tokens, sampler=GpuPeakSampler)
    typer.echo(format_run(report))
    raise typer.Exit(0 if report.outcome in {"completed", "pass"} else 1)


@app.command()
def trial(
    name: str = typer.Argument("ai-012", help="Trial name: ai-012, ai-019 or bugfix"),
    out: str = "tests/fixtures/hardware/qwen_generated.json",
    max_attempts: int = 3,
    think_attempts: int = typer.Option(0, help="Extra deeper-reasoning attempts after the fast ones (bugfix trial)"),
) -> None:
    """Supervised local trial: objective validation, bounded repair attempts, evidence recorded."""
    import json
    from pathlib import Path

    from aiad.core.fixture_validation import (
        CASES,
        extract_json,
        validate_case,
        validate_fixtures,
    )
    from aiad.core.trial_defs import case_prompt
    from aiad.core.trials import run_trial

    if name == "bugfix":
        from aiad.core.bugfix_trial import run_case

        fixtures = Path(out) if out != "tests/fixtures/hardware/qwen_generated.json" else Path("tests/fixtures/bugfix")
        conn = _db()
        failed = 0
        for case_dir in sorted(p for p in fixtures.iterdir() if p.is_dir()):
            r = run_case(
                case_dir, conn, max_attempts=max_attempts, think_attempts=think_attempts, sampler=GpuPeakSampler
            )
            status = "PASS" if r.passed else "FAIL"
            typer.echo(f"{case_dir.name}: {status} in {len(r.attempts)} attempt(s)"
                       + (f" - {r.errors[0][:100]}" if r.errors and not r.passed else ""))
            if r.passed:
                typer.echo(r.diff)
            failed += 0 if r.passed else 1
        raise typer.Exit(1 if failed else 0)
    if name == "ai-019":
        from aiad.core.doctor_guide import doctor_guide_prompt, validate_doctor_guide

        res = run_trial(
            _db(), doctor_guide_prompt(), validate_doctor_guide, category="documentation",
            validator_name="doctor-guide-vs-cli", max_attempts=max_attempts, max_tokens=1200,
            timeout=300.0, repair_suffix="Return the complete corrected Markdown guide only.",
            sampler=GpuPeakSampler,
        )
        for i, a in enumerate(res.attempts, 1):
            typer.echo(f"attempt {i}: {a.outcome} obs#{a.observation_id}")
        target = Path("docs/guides/doctor.md") if out.endswith("qwen_generated.json") else Path(out)
        if res.passed and res.final_text:
            text = res.final_text.strip()
            if text.startswith("```"):
                text = text.split(chr(10), 1)[1].rsplit("```", 1)[0].strip()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text + chr(10), encoding="utf-8")
            typer.echo(f"PASS: written to {target}")
            raise typer.Exit(0)
        typer.echo("FAIL: " + "; ".join(res.final_errors[:8]))
        raise typer.Exit(1)
    if name != "ai-012":
        raise typer.BadParameter("only ai-012, ai-019 and bugfix are defined")
    conn = _db()
    fixtures: dict = {}
    failed: list[str] = []
    for case in CASES:  # one small request per case: avoids output-budget truncation
        res = run_trial(
            conn, case_prompt(case), lambda t, c=case: validate_case(c, t),
            category="fixture-generation", validator_name="hardware-fixture-case",
            max_attempts=max_attempts, max_tokens=900, timeout=300.0,
            repair_suffix="Return the complete corrected JSON object only.", sampler=GpuPeakSampler,
        )
        typer.echo(f"{case}: {'PASS' if res.passed else 'FAIL'} in {len(res.attempts)} attempt(s)")
        if res.passed and res.final_text:
            raw = extract_json(res.final_text)
            fixtures[case] = raw[case] if set(raw) == {case} else raw
        else:
            failed.append(f"{case}: {'; '.join(res.final_errors[:3])}")
    if failed:
        typer.echo("FAILED cases (kept out of the fixture file):" + chr(10) + chr(10).join("  " + f for f in failed))
    # Always keep the cases Qwen got right (validated); failed cases are never written.
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(fixtures, indent=2) + chr(10), encoding="utf-8")
    typer.echo(f"{len(fixtures)}/{len(CASES)} Qwen-generated cases passed validation; written to {out}")
    if not failed:
        assert not validate_fixtures(json.dumps(fixtures))
    raise typer.Exit(1 if failed else 0)


@app.command()
def propose(
    task: str,
    repo: str = typer.Option(..., help="Repository root to read (never modified)"),
    attempts: int = 3,
) -> None:
    """Propose a patch for a task using a local model. Prints a diff; never writes to the repo."""
    from aiad.context.repository import IndexFailure, RepositoryIndex
    from aiad.core.agent import propose_patch

    index = RepositoryIndex(default_data_dir() / "repo-index")
    try:
        project = index.attach(Path(repo))
        index.index(project.project_id)
        result = propose_patch(
            task, index, project.project_id, _db(), max_attempts=attempts,
            think_attempts=2, sampler=GpuPeakSampler
        )
    except IndexFailure as exc:
        typer.echo(f"Cannot attach or index the repository: {exc}")
        raise typer.Exit(2) from exc
    finally:
        index.close()
    typer.echo(f"Route   : {result.route.action} {result.route.model_id or ''} - {redact(result.route.reason)}")
    for note in result.notes:
        typer.echo(f"Note    : {note}")
    typer.echo(f"Attempts: {len(result.attempts)}")
    if result.passed:
        typer.echo(f"Files   : {', '.join(result.files)}")
        typer.echo(f"Why     : {redact(result.explanation)}")
        typer.echo("--- proposed diff (not applied) ---")
        typer.echo(result.diff)
        typer.echo("Review it, then apply it yourself. Nothing was written to the repository.")
        raise typer.Exit(0)
    typer.echo("No valid patch: " + redact("; ".join(result.errors[:3])))
    if result.escalation_note:
        typer.echo(result.escalation_note)
    raise typer.Exit(1)


@app.command()
def attach(root: str = typer.Argument(..., help="Repository root to attach (read-only)")) -> None:
    """Attach and index a repository so the UI and `propose` can use it. Never modifies it."""
    from aiad.context.repository import IndexFailure, RepositoryIndex

    index = RepositoryIndex(default_data_dir() / "repo-index")
    try:
        project = index.attach(Path(root))
        report = index.index(project.project_id)
    except IndexFailure as exc:
        typer.echo(f"Cannot attach: {exc}")
        raise typer.Exit(2) from exc
    finally:
        index.close()
    typer.echo(f"Attached {project.root}")
    typer.echo(f"Project : {project.project_id}")
    typer.echo(f"Indexed : {report.updated} updated, {report.unchanged} unchanged, {len(report.skipped)} skipped")


@app.command()
def detach(root: str = typer.Argument(..., help="Attached repository root (or project id) to forget")) -> None:
    """Remove an attached project and its index. The repository itself is never touched."""
    from aiad.context.repository import IndexFailure, RepositoryIndex

    if not (default_data_dir() / "repo-index" / "repository-index.sqlite3").exists():
        typer.echo("No projects attached.")
        raise typer.Exit(1)
    index = RepositoryIndex(default_data_dir() / "repo-index")
    try:
        project = index.detach(root)
    except IndexFailure as exc:
        typer.echo(f"Cannot detach: {exc}")
        raise typer.Exit(1) from exc
    finally:
        index.close()
    typer.echo(f"Detached {project.root}")
    typer.echo(f"Project : {project.project_id}")


@app.command()
def projects() -> None:
    """List attached projects."""
    from aiad.context.repository import RepositoryIndex

    if not (default_data_dir() / "repo-index" / "repository-index.sqlite3").exists():
        typer.echo("No projects attached. Use: ai-router attach PATH")
        return
    index = RepositoryIndex(default_data_dir() / "repo-index")
    try:
        for pid, root in index.conn.execute("SELECT project_id, root FROM projects ORDER BY root"):
            typer.echo(f"{pid}  {root}")
    finally:
        index.close()


@app.command("market-explain")
def market_explain(
    decision_file: str = typer.Argument(..., help="JSON file holding a MIA decision payload"),
    as_of: str = typer.Option(None, help="Judge freshness as of this ISO time (default: now)"),
    freshness: float = typer.Option(120.0, help="Seconds before an observation counts as stale"),
    as_json: bool = typer.Option(False, "--json", help="Print the full result as JSON"),
) -> None:
    """Explain a MIA decision with a local model. Advisory only; validated before it is shown."""
    import json
    from datetime import UTC, datetime

    from aiad.intelligence.contracts import IntelligenceRequest
    from aiad.intelligence.runner import run_intelligence

    context = json.loads(Path(decision_file).read_text(encoding="utf-8"))
    when = datetime.fromisoformat(as_of) if as_of else None
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    request = IntelligenceRequest(
        domain="market", task="explain_decision", context=context,
        constraints={"freshness_seconds": freshness},
    )
    result = run_intelligence(request, _db(), now=when, sampler=GpuPeakSampler)
    if as_json:
        typer.echo(result.model_dump_json(indent=2))
    else:
        typer.echo(f"Status      : {result.status}   (advisory; not investment advice)")
        typer.echo(f"Data quality: {result.data_quality.get('level')}")
        for w in result.warnings:
            typer.echo(f"Warning     : {redact(w)}")
        if result.result:
            typer.echo(f"Summary     : {redact(result.result['summary'])}")
            for d in result.result["drivers"]:
                typer.echo(f"  - {redact(d['statement'])}  [{', '.join(d['evidence'])}]")
            for key in ("contradictions", "risk_flags", "missing_information"):
                for item in result.result.get(key, []):
                    typer.echo(f"  {key}: {redact(item)}")
            typer.echo(f"Uncertainty : {redact(result.result.get('uncertainty', ''))}")
        failed = [c for c in result.validation.checks if not c.passed]
        typer.echo("Validation  : " + ("passed" if result.validation.passed else "FAILED")
                   + f" ({len(result.validation.checks)} checks)"
                   + ("; " + "; ".join(f"{c.name}: {c.detail}" for c in failed) if failed else ""))
        modes = ", ".join(f"{m.mode}:{m.outcome}" for m in result.model_path)
        typer.echo(f"Model       : {result.model_path[0].model_id if result.model_path else 'none'}  [{modes}]  "
                   f"{result.usage.completion_tokens} tokens, {result.usage.seconds}s")
    raise typer.Exit(0 if result.status == "ok" else 1)


client_app = typer.Typer(help="Service clients (for example MIA) that call the intelligence API")
app.add_typer(client_app, name="client")


@client_app.command("add")
def client_add(
    name: str,
    tag: list[str] = typer.Option(None, "--tag", help="Registry tag (repeatable), e.g. market"),  # noqa: B008
    capability: list[str] = typer.Option(  # noqa: B008
        None, "--capability", help="Allowed capability (repeatable), e.g. text/generate or market/*; default: all"),
    description: str = typer.Option(None, "--description", help="Short description shown in the registry"),
) -> None:
    """Create a client and print its token ONCE. Only a hash is stored."""
    from aiad.security.clients import create_client

    try:
        token = create_client(_db(), name, tags=tag or None, capabilities=capability or None, description=description)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Client {name!r} created. Token (shown once, store it in the client's secret store):")
    typer.echo(token)


@client_app.command("list")
def client_list() -> None:
    """List clients (never shows tokens)."""
    from aiad.security.clients import list_clients

    rows = list_clients(_db())
    if not rows:
        typer.echo("No clients. Create one with: ai-router client add NAME")
    for r in rows:
        state = "revoked" if r["revoked_at"] else "active"
        caps = ",".join(r["capabilities"]) if r["capabilities"] is not None else "all"
        typer.echo(f"{r['name']}  {state}  scopes={r['scopes']}  capabilities={caps}  tags={','.join(r['tags']) or '-'}"
                   f"  last used={r['last_used_at'] or 'never'}")


@client_app.command("set")
def client_set(
    name: str,
    tag: list[str] = typer.Option(None, "--tag", help="Replace the tags (repeatable)"),  # noqa: B008
    capability: list[str] = typer.Option(None, "--capability", help="Replace the allowed capabilities (repeatable)"),  # noqa: B008
    all_capabilities: bool = typer.Option(False, "--all-capabilities", help="Allow every capability again"),
    description: str = typer.Option(None, "--description"),
) -> None:
    """Change a client's registry metadata (tags, capabilities, description). The token is unchanged."""
    from aiad.security.clients import update_metadata

    try:
        changed = update_metadata(_db(), name, tags=tag or None, capabilities=capability or None,
                                  all_capabilities=all_capabilities, description=description)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo("Updated." if changed else f"Nothing changed (unknown client {name!r} or no option given).")


@client_app.command("revoke")
def client_revoke(name: str) -> None:
    """Revoke a client's token immediately."""
    from aiad.security.clients import revoke

    typer.echo("Revoked." if revoke(_db(), name) else f"No active client named {name!r}.")


reference_app = typer.Typer(help="Reference alerts (Liquide) kept as evidence and compared daily with MIA")
app.add_typer(reference_app, name="reference")


@reference_app.command("add")
def reference_add(
    symbol: str,
    event: str = typer.Option(..., help="e.g. TARGET_HIT, EXIT, CONVERTED, ENTRY"),
    session: str = typer.Option(..., help="Trading date YYYY-MM-DD"),
    at: str = typer.Option("", help="Alert time with offset, e.g. 2026-10-02T10:41:00+05:30 (optional)"),
    published: str = typer.Option("{}", help="JSON of the figures the alert published"),
) -> None:
    """Record one reference alert by hand."""
    import json

    from pydantic import ValidationError

    from aiad.reference.ledger import ReferenceAlert, add_alert

    try:
        alert = ReferenceAlert.model_validate({
            "symbol": symbol, "event": event, "session": session, "alert_at": at or None,
            "published": json.loads(published),
        })
        added = add_alert(_db(), alert)
    except (ValidationError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo("Recorded." if added else "Already recorded; nothing changed.")


@reference_app.command("import")
def reference_import(path: Path) -> None:
    """Import a JSON file of transcribed alerts (MIA's reference_alerts.json shape works)."""
    from aiad.reference.ledger import import_file

    c = import_file(_db(), path)
    typer.echo(f"added={c['added']} duplicate={c['duplicate']} unreadable={c['unreadable']}")


@reference_app.command("inbox")
def reference_inbox(folder: Path, session: str = typer.Option("", help="Trading date for these screenshots")) -> None:
    """Take in screenshots from a folder: hash, archive if a drive is configured, queue for transcription."""
    from datetime import date as _date

    from aiad.reference import archive
    from aiad.reference.ledger import add_pending_image

    day = _date.fromisoformat(session) if session else None
    conn = _db()
    new = dup = bad = 0
    for f in sorted(folder.iterdir()) if folder.is_dir() else []:
        if f.suffix.lower() not in archive.IMAGE_SUFFIXES:
            continue
        try:
            digest, where, note = archive.archive_image(f, session or "undated")
            if add_pending_image(conn, digest, where, day):
                new += 1
            else:
                dup += 1
            if where is None:
                typer.echo(f"{f.name}: kept as evidence record only ({note})")
        except (OSError, ValueError) as exc:
            bad += 1
            typer.echo(f"{f.name}: skipped ({exc})")
    typer.echo(f"new={new} duplicate={dup} skipped={bad}. Screenshots stay PENDING until transcribed.")


@reference_app.command("daily")
def reference_daily(
    session: str = typer.Option("", help="Trading date YYYY-MM-DD (default: today, IST)"),
    mia_url: str = typer.Option("", help="MIA address (default: AIAD_MIA_URL or http://127.0.0.1:8001)"),
) -> None:
    """Compare the day's reference alerts with MIA's ideas and record the report."""
    import json
    from datetime import UTC, datetime

    from aiad.intelligence.connectors.mia import ConnectorError, MiaConnector
    from aiad.reference.compare import IST
    from aiad.reference.daily import run_daily

    day = datetime.fromisoformat(session).date() if session else datetime.now(UTC).astimezone(IST).date()
    try:
        connector = MiaConnector(mia_url or None)
    except ConnectorError:
        connector = None
    out = run_daily(_db(), day, connector)
    typer.echo(json.dumps({"status": out["status"], "summary": out["report"]["summary"],
                           "notes": out["report"]["notes"], "cumulative": out["cumulative"]}, indent=2))
    raise typer.Exit(0 if out["status"] in {"OK", "NO_REFERENCE"} else 2)


@reference_app.command("status")
def reference_status() -> None:
    """Ledger counts, cumulative comparison and the archive drive state."""
    import json

    from aiad.reference import archive, compare, ledger

    conn = _db()
    st = archive.status()
    typer.echo(json.dumps({"alerts": ledger.counts(conn), "cumulative": compare.cumulative(conn),
                           "archive": {"configured": st.configured, "available": st.available,
                                       "path": st.path, "free_gb": round(st.free_bytes / 1e9, 1) if st.free_bytes else None,
                                       "detail": st.detail}}, indent=2))


@app.command()
def route(
    category: str = typer.Argument(..., help="Task category, e.g. documentation, refactor"),
    risk: str = typer.Option("LOW", help="LOW, MEDIUM or HIGH"),
    security_sensitive: bool = False,
    privacy: str = typer.Option("ASK_BEFORE_CLOUD", help="LOCAL_ONLY, ASK_BEFORE_CLOUD, AUTO, CLOUD_ALLOWED"),
    attempts: int = typer.Option(0, help="Local attempts already made"),
    no_validator: bool = typer.Option(False, help="No objective validator exists for this task"),
    endpoint: str = DEFAULT_ENDPOINT,
) -> None:
    """Show the routing decision for a task (read-only; runs nothing)."""
    from aiad.core.router import PrivacyMode, Risk, TaskProfile
    from aiad.core.router import route as decide
    from aiad.hardware.detector import snapshot
    from aiad.hardware.planner import max_model_weight_for_gguf_probe, should_probe_gguf
    from aiad.models.registry import build_registry
    from aiad.providers.ollama_discovery import discover

    profile = TaskProfile(
        category=category, risk=Risk(risk.upper()), security_sensitive=security_sensitive,
        privacy_mode=PrivacyMode(privacy.upper()), local_attempts=attempts,
        validation_available=not no_validator,
    )
    snap = snapshot()
    models = build_registry(discover(
        endpoint, include_gguf=should_probe_gguf(snap),
        max_model_weight_bytes=max_model_weight_for_gguf_probe(snap),
    ))
    d = decide(profile, models, snap, _db())
    typer.echo(f"Action  : {d.action}" + (f" -> {d.provider}" if d.provider else ""))
    if d.model_id:
        typer.echo(f"Model   : {d.model_id} (trust: {d.trust.value if d.trust else 'n/a'})")
    if d.plan:
        typer.echo(f"Plan    : {d.plan.strategy}")
    typer.echo(f"Review  : {'required' if d.review_required else 'not required'}"
               + ("; cloud approval required" if d.requires_approval else ""))
    typer.echo(f"Reason  : {redact(d.reason)}")
    if d.fallbacks:
        typer.echo(f"Fallback: {', '.join(d.fallbacks)}")
    if d.escalation_provider:
        typer.echo(f"If escalated: {d.escalation_provider}")


@app.command()
def trust() -> None:
    """Trust level per model and category, with the reasons (evidence only, never assumed)."""
    from aiad.models.trust import assess

    conn = _db()
    rows = conn.execute(
        "SELECT DISTINCT COALESCE(model_digest, model_id), model_id, task_category "
        "FROM capability_observations ORDER BY 2, 3"
    ).fetchall()
    if not rows:
        typer.echo("No observations recorded yet.")
    for key, model_id, category in rows:
        a = assess(conn, key, category)
        rate = f"{a.pass_rate:.0%}" if a.pass_rate is not None else "n/a"
        typer.echo(
            f"{model_id}  {category}: {a.level.value}  eligible={a.eligible} pass={rate} "
            f"reviewed={a.reviewed} infra_errors={a.infra_errors} signoff={'yes' if a.signed_off else 'no'}"
        )
        typer.echo("    " + "; ".join(a.reasons))


@app.command()
def review(
    observation_id: int,
    decision: str = typer.Argument(..., help="pass or fail"),
    by: str = typer.Option(..., help="Reviewer name, e.g. Claude, Codex, owner"),
    note: str = "",
) -> None:
    """Record a reviewer's decision on one observation. A local model cannot review itself."""
    from aiad.storage.reviews import add_review

    try:
        rid = add_review(_db(), observation_id, by, decision, note)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Recorded review #{rid} on observation #{observation_id}")


@app.command()
def signoff(
    model: str = typer.Argument(..., help="Model digest (preferred) or id"),
    category: str = typer.Argument(...),
    by: str = typer.Option(..., help="Supervisor name"),
    note: str = "",
    revoke: bool = False,
) -> None:
    """Record (or revoke) a supervisor sign-off for a model/category."""
    from aiad.storage.reviews import add_signoff, revoke_signoff

    try:
        if revoke:
            typer.echo(f"Revoked {revoke_signoff(_db(), model, category)} sign-off(s)")
        else:
            typer.echo(f"Recorded sign-off #{add_signoff(_db(), model, category, by, note)}")
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def evidence() -> None:
    """Show recorded observations per model and category (sample sizes, no trust claim)."""
    rows = summary(_db())
    if not rows:
        typer.echo("No observations recorded yet.")
    for r in rows:
        typer.echo(
            f"{r['model_id']}  {r['task_category']}: runs={r['runs']} pass={r['passed']} "
            f"fail={r['failed']} infra_errors={r['infra_errors']} unvalidated={r['unvalidated']}"
        )


@app.command()
def init() -> None:
    """Create the data directory and database."""
    path = default_data_dir() / "aiad.sqlite3"
    conn = connect(path)
    version = migrate(conn)
    conn.close()
    typer.echo(f"{path} schema v{version}")


@app.command()
def warm(unload: bool = typer.Option(False, "--unload", help="free the GPU (after the close)"),
         model: str = typer.Option(None, help="model tag; default: the one AIAD would pick"),
         until: str = typer.Option(None, "--until", help="end HH:MM IST of today's session window (the host "
                                                          "watchdog passes it; without it: the end already told today, "
                                                          "else the idle keep-alive)"),
         endpoint: str = DEFAULT_ENDPOINT) -> None:
    """Load the local model to the end of today's session window (the host watchdog) or unload it."""
    from aiad.core.warm import warm as warm_model
    result = warm_model(endpoint, unload=unload, model=model, until=until)
    adm = result.get("admission")
    shown = {k: v for k, v in result.items() if k != "admission"}
    if adm:   # T-221: the planner's verdict for the warmed model, readable in the timer's journal
        shown["admission"] = f"{adm['outcome']} {adm['strategy']} ({'; '.join(adm['reasons'])})"
    typer.echo(" · ".join(f"{k}: {v}" for k, v in shown.items()))
    raise typer.Exit(0 if result["status"] in {"loaded", "unloaded"} else 1)


def serve_bind_host() -> str:
    """T-795: 0.0.0.0 only inside a container on a private network, and only together with AIAD_SERVICE_HOST (the one
    name MIA may use). Anything else, or 0.0.0.0 without that name, binds loopback as before."""
    from aiad.api.app import service_hosts

    host = os.environ.get("AIAD_BIND_HOST", "127.0.0.1").strip()
    if host == "0.0.0.0" and service_hosts():  # private compose network only (T-795)
        return host
    return "127.0.0.1"


@app.command()
def serve(port: int = 8766) -> None:
    """Run the API on 127.0.0.1 with a per-run session token written to the data directory.

    The token file lets the local UI server (not the browser) authenticate. It is not printed.
    The port is bound before the token is written, so a failed start never replaces a good token.
    """
    import socket

    from aiad.api.app import create_app

    bind_host = serve_bind_host()

    import time

    # A restart must not fail while the previous run's connections sit in TIME_WAIT (5 Oct: aiad-api crashed
    # in a restart loop after a deploy). SO_REUSEADDR on POSIX still refuses a second *listening* socket;
    # on Windows SO_EXCLUSIVEADDRUSE keeps another process from taking the port. Bounded wait, then give up.
    deadline = time.monotonic() + 30
    while True:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((bind_host, port))
            break
        except OSError as exc:
            sock.close()
            if time.monotonic() >= deadline:
                typer.echo(f"Port {port} is not available ({exc.strerror}); choose another with --port.")
                raise typer.Exit(1) from exc
            time.sleep(1)
    token = secrets.token_urlsafe(32)
    token_file = default_data_dir() / "session_token"
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(token, encoding="utf-8")
    try:
        token_file.chmod(0o600)  # best effort; Windows ACLs differ
    except OSError:
        pass
    typer.echo(f"API on http://{bind_host}:{port}  (session token written to {token_file})")
    from aiad.news import job as news_job

    # T-1159: AIAD is the news writer unless MARKETMIND_NEWS_WRITER=server (then MIA's server is, never both).
    if news_job.register_writer():
        typer.echo("News ingestion: AIAD is the news writer (MARKETMIND_NEWS_WRITER).")
    config = uvicorn.Config(create_app(token), log_level="warning")
    uvicorn.Server(config).run(sockets=[sock])


knowledge_app = typer.Typer(help="Knowledge store (documents published by host applications)")
app.add_typer(knowledge_app, name="knowledge")


@knowledge_app.command("import-sqlite")
def knowledge_import(path: str, merge: bool = typer.Option(False, "--merge", help="Add only documents AIAD does not have yet")) -> None:
    """Copy an existing host knowledge database (same schema, read-only) into AIAD (empty store, or --merge)."""
    from aiad.knowledge.store import import_from_sqlite

    try:
        counts = import_from_sqlite(path, merge=merge)
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo("Imported: " + ", ".join(f"{k}={v}" for k, v in counts.items()))


@knowledge_app.command("metrics")
def knowledge_metrics() -> None:
    """Document and chunk counts of the knowledge store."""
    import json

    from aiad.knowledge.store import get_metrics

    typer.echo(json.dumps(get_metrics(), indent=2, default=str))


@knowledge_app.command("evaluate")
def knowledge_evaluate(
    dataset: str = typer.Option("docs/evaluation/knowledge_heldout_v1.json", help="Held-out question set"),
    embed_model: str = typer.Option("", help="Local Ollama embedding model for the learned arm, e.g. nomic-embed-text:v1.5"),
    endpoint: str = typer.Option(DEFAULT_ENDPOINT, help="Ollama endpoint (local only)"),
    compress_budget: int = typer.Option(300, help="Character budget for the context compressor check"),
) -> None:
    """T-118: compare BM25, the store's hashed vectors, the production hybrid and (optional) learned embeddings."""
    import json

    from aiad.knowledge.evaluation import compare_retrievers

    typer.echo(json.dumps(compare_retrievers(dataset, embed_model=embed_model or None, endpoint=endpoint,
                                               compress_budget=compress_budget), indent=2))


@knowledge_app.command("intake")
def knowledge_intake(mia_url: str = typer.Option("", help="MIA Orchestrator (default: AIAD_MIA_URL)")) -> None:
    """Pull recent Orchestrator evidence from MIA into the knowledge store (run by a timer)."""
    import json

    from aiad.intelligence.connectors.mia import ConnectorError, MiaConnector
    from aiad.knowledge.intake import run_once

    try:
        connector = MiaConnector(mia_url or None)
    except ConnectorError as exc:
        raise typer.BadParameter(str(exc)) from exc
    out = run_once(connector)
    typer.echo(json.dumps(out))
    raise typer.Exit(0 if out["status"] == "OK" else 2)


news_app = typer.Typer(help="News ingestion (T-1159: AIAD is the single news writer)")
app.add_typer(news_app, name="news")


@news_app.command("ingest")
def news_ingest() -> None:
    """Run one news batch now (refused when MARKETMIND_NEWS_WRITER=server: the server is the writer then)."""
    import json

    from aiad.news.job import run_once
    from aiad.news.writer import aiad_writes

    if not aiad_writes():
        typer.echo(json.dumps({"status": "REFUSED", "reason": "MARKETMIND_NEWS_WRITER=server: MIA's server is the news writer"}))
        raise typer.Exit(2)
    out = run_once()
    typer.echo(json.dumps(out))
    raise typer.Exit(0 if out["status"] in {"OK", "DEGRADED"} else 2)


@news_app.command("archive-import")
def news_archive_import(
    source: str = typer.Argument("-", help="The server's news_history export (- = stdin)"),
    verify_only: bool = typer.Option(False, "--verify-only", help="Write nothing; check the copy against the stream"),
) -> None:
    """T-1257: copy MIA's stored headlines (server export stream) into this news store, then verify the copy.
    Idempotent; exit 0 = PASSED, 2 = FAILED, 3 = BUSY (the news writer lease is held; run again)."""
    import json
    import socket
    import sys

    from aiad.news import archive, store

    conn = store.connect(timeout=10.0)
    try:
        handle = sys.stdin if source == "-" else open(source, encoding="utf-8")  # noqa: SIM115 - closed below
        try:
            out = archive.run(conn, handle, verify_only=verify_only,
                              holder=f"archive-import:{socket.gethostname()}:{os.getpid()}")
        finally:
            if handle is not sys.stdin:
                handle.close()
    finally:
        conn.close()
    typer.echo(json.dumps(out, indent=1))
    raise typer.Exit({"PASSED": 0, "BUSY": 3}.get(out["status"], 2))


providers_app = typer.Typer(help="Analysis providers: local Qwen and (opt-in per machine) Claude/Codex CLIs")
app.add_typer(providers_app, name="providers")


@providers_app.command("check")
def providers_check() -> None:
    """Ask each configured cloud provider a tiny question and report whether it answers or is limited."""
    from aiad.providers import cli_agents

    typer.echo(f"Order: {','.join(cli_agents.provider_order())}")
    for name in ("claude", "codex"):
        answer = cli_agents.ask(name, "Reply with the single word OK.", timeout=90)
        typer.echo(f"{name:7} {'OK' if answer.text else answer.failure} ({answer.detail}, {answer.seconds:.1f}s)")


@providers_app.command("compare")
def providers_compare() -> None:
    """How often local Qwen agrees with the cloud answers it shadowed (basis for cutting cloud)."""
    import json

    from aiad.intelligence.comparison import summary

    typer.echo(json.dumps(summary(_db()), indent=2))
