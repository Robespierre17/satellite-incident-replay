"""Command line for the Helios incident replay."""

from __future__ import annotations

from importlib.metadata import version
from pathlib import Path
from typing import NoReturn

import typer
from gsda.errors import GsdaError

from sire.assumptions import assumption_lines
from sire.load import load_timeline
from sire.models import ReplayDocument, dump_replay
from sire.page import render_page
from sire.replay import build_replay

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Replay a gsda timeline as incidents: what broke, and why.",
)


def _version(value: bool) -> None:
    if value:
        typer.echo(version("sire"))
        raise typer.Exit


@app.callback()
def main(
    version_flag: bool = typer.Option(
        False,
        "--version",
        callback=_version,
        is_eager=True,
        help="Print the package version and exit.",
    ),
) -> None:
    """Replay a gsda timeline as incidents: what broke, and why."""


@app.command("summary")
def summary_command(
    source: Path | None = typer.Argument(
        None, help="Canonical timeline JSON. Defaults to the vendored Helios week."
    ),
) -> None:
    """Print the gsda headline and what those numbers mean."""
    document = _load(source)
    for line in document.gsda_lines:
        typer.echo(line)
    typer.echo()
    for finding in document.findings:
        typer.echo(finding.text)


@app.command("replay")
def replay_command(
    source: Path | None = typer.Argument(
        None, help="Canonical timeline JSON. Defaults to the vendored Helios week."
    ),
    html: Path | None = typer.Option(None, "--html", help="Write the self-contained replay page."),
    json_out: Path | None = typer.Option(None, "--json", help="Write the replay document as JSON."),
) -> None:
    """Write the replay page and the incident reports."""
    document = _load(source)
    if html is not None:
        html.write_text(render_page(document), encoding="utf-8")
        typer.echo(f"wrote {html}")
    if json_out is not None:
        json_out.write_text(dump_replay(document), encoding="utf-8")
        typer.echo(f"wrote {json_out}")
    for line in document.gsda_lines:
        typer.echo(line)
    typer.echo()
    for incident in document.incidents:
        typer.echo(f"{incident.id}  {incident.summary}")


@app.command("assumptions")
def assumptions_command() -> None:
    """Print the model behind the replay."""
    for line in assumption_lines():
        typer.echo(line)
        typer.echo()


def _load(source: Path | None) -> ReplayDocument:
    if source is not None and not source.is_file():
        _fail(f"not a file: {source}")
    try:
        dataset = load_timeline(source)
    except (GsdaError, OSError, ValueError) as exc:
        _fail(str(exc))
    return build_replay(dataset)


def _fail(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(1)
