"""``ai-router channel ...``: the owner's commands for the channel watch.

``rates``   build the channel's measured record per setup bucket from the R-117 audit store.
``replay``  run a recorded day (a JSON file of posts) through the whole chain with our recorded bars.
``status``  the watch's state in plain words.
"""
from __future__ import annotations

import json
from pathlib import Path

import typer

from aiad.channel_watch import base_rates

app = typer.Typer(help="Channel watch: the read-only watcher of the studied Telegram option-alert channel", no_args_is_help=True)


@app.command("rates")
def rates(audit_dir: Path = typer.Argument(..., help="The R-117 audit store folder (trades.json, verified.json)"),
          out: Path | None = typer.Option(None, help="Where to write the table (default: the ai data folder)")) -> None:
    """Build the channel's measured record per setup bucket (aggregates only). Needs core/ on PYTHONPATH for shared.session."""
    from aiad.channel_watch.window import Clock
    table = base_rates.build_from_audit(audit_dir, Clock(), out)
    typer.echo(f"{table['trades_counted']} judged trades counted into {len(table['cells'])} buckets: {out or base_rates.table_path()}")


@app.command("replay")
def replay(posts_file: Path = typer.Argument(..., help="A JSON file of recorded posts of ONE day (post_id, at, text, reply_to)"),
           db: Path | None = typer.Option(None, help="A store file for the replay (default: a new file beside the posts)")) -> None:
    """Replay one recorded day through parse -> evidence -> after-day -> report with our recorded bars (no live quote)."""
    from aiad.channel_watch.readers import Readers
    from aiad.channel_watch.source import RecordedSource
    from aiad.channel_watch.watcher import replay_day
    from aiad.channel_watch.window import Clock
    source = RecordedSource(posts_file)
    if not source.posts:
        typer.echo("The file holds no posts.")
        raise typer.Exit(1)
    target = db or posts_file.with_suffix(".replay.sqlite3")
    report = replay_day(source, Readers(), Clock(), source.posts[0].at.date(), db=target)
    typer.echo(json.dumps(report, indent=2))


@app.command("status")
def status() -> None:
    """The watch's state in plain words."""
    from aiad.channel_watch import ingest
    typer.echo(json.dumps(ingest.runtime().status(), indent=2))
