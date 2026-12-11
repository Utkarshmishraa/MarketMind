"""ai-router: the news service's commands (serve, client tokens, news batches)."""
from __future__ import annotations

import os

import typer
import uvicorn

from aiad.storage.db import connect, default_data_dir, migrate

app = typer.Typer(no_args_is_help=True, add_completion=False)


def _db():
    conn = connect(default_data_dir() / "aiad.sqlite3")
    migrate(conn)
    return conn


def serve_bind_host() -> str:
    """T-795: 0.0.0.0 only inside a container on a private network, and only together with AI_SERVICE_HOST (the one
    name core may use). Anything else, or 0.0.0.0 without that name, binds loopback as before."""
    from aiad.api.app import service_hosts

    host = os.environ.get("AI_BIND_HOST", "127.0.0.1").strip()
    if host == "0.0.0.0" and service_hosts():  # private compose network only (T-795)
        return host
    return "127.0.0.1"


@app.command()
def serve(port: int = 8766) -> None:
    """Run the news API (127.0.0.1, or the compose network) and start the one news writer."""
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
    typer.echo(f"API on http://{bind_host}:{port}")
    from aiad import central_logs

    # T-3415: warnings and errors (and named events) reach the central log store; the console keeps every line
    if central_logs.configure() is not None:
        typer.echo("Logs: sent to MarketMind's central log store as AI.")
    from aiad.news import job as news_job

    # T-1159 / T-1257: this service is the one news writer
    if news_job.register_writer():
        typer.echo("News ingestion: this service is the news writer.")
    config = uvicorn.Config(create_app(), log_level="warning")
    uvicorn.Server(config).run(sockets=[sock])


client_app = typer.Typer(help="Service clients (for example the broker) that call the news API")
app.add_typer(client_app, name="client")


@client_app.command("add")
def client_add(
    name: str,
    tag: list[str] = typer.Option(None, "--tag", help="Registry tag (repeatable), e.g. market"),  # noqa: B008
    capability: list[str] = typer.Option(  # noqa: B008
        None, "--capability", help="Allowed capability (repeatable), e.g. news/read; default: all"),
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


news_app = typer.Typer(help="News ingestion (T-1159: this service is the single news writer)")
app.add_typer(news_app, name="news")


@news_app.command("ingest")
def news_ingest() -> None:
    """Run one news batch now (the store's writer lease keeps it apart from the clock's run)."""
    import json

    from aiad.news.job import run_once
    out = run_once()
    typer.echo(json.dumps(out))
    raise typer.Exit(0 if out["status"] in {"OK", "DEGRADED"} else 2)


@news_app.command("archive-import")
def news_archive_import(
    source: str = typer.Argument("-", help="The server's news_history export (- = stdin)"),
    verify_only: bool = typer.Option(False, "--verify-only", help="Write nothing; check the copy against the stream"),
) -> None:
    """T-1257: copy core's stored headlines (server export stream) into this news store, then verify the copy.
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


@news_app.command("drishti-saved")
def news_drishti_saved(folder: str = typer.Argument(..., help="A saved Drishti discovery run folder (<UTC stamp>)")) -> None:
    """T-4117/T-4118: load the news of a saved, already-paid Drishti run into the news store (0 credits, no request).
    Idempotent; exit 0 = LOADED, 3 = BUSY (the news writer lease is held; run again)."""
    import json
    from pathlib import Path

    from aiad.news import drishti, store

    conn = store.connect(timeout=10.0)
    try:
        out = drishti.load_saved(conn, Path(folder))
    finally:
        conn.close()
    typer.echo(json.dumps(out))
    raise typer.Exit(0 if out["status"] == "LOADED" else 3)


if __name__ == "__main__":
    app()
