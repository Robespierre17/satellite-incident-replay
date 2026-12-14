"""CLI paths, including a timeline that is not the Helios week."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from gsda.models import CanonicalDataset
from typer.testing import CliRunner

from sire.cli import app
from sire.page import render_page
from sire.replay import build_replay

runner = CliRunner()


def test_summary_prints_the_gsda_lines_and_the_split() -> None:
    from gsda.summary import summarize

    from sire.load import load_timeline

    result = runner.invoke(app, ["summary"])
    document = build_replay(load_timeline())
    assert result.exit_code == 0
    loss = next(line for line in summarize(load_timeline()) if "downlink lost" in line)
    assert loss in result.stdout
    assert document.findings[0].text in result.stdout


def test_replay_writes_html_and_json(tmp_path: object) -> None:
    from pathlib import Path

    folder = tmp_path if isinstance(tmp_path, Path) else Path(".")
    html = folder / "replay.html"
    payload = folder / "replay.json"
    result = runner.invoke(app, ["replay", "--html", str(html), "--json", str(payload)])
    assert result.exit_code == 0
    text = html.read_text(encoding="utf-8")
    assert "Incident reports" in text
    document = json.loads(payload.read_text(encoding="utf-8"))
    from sire.load import load_timeline

    expected = build_replay(load_timeline())
    assert document["schema_version"] == "1.0.0"
    assert document["headlines"]["double_booked_passes"] == expected.headlines.double_booked_passes
    assert document["headlines"]["physical_loss_bytes"] == expected.headlines.physical_loss_bytes


def test_assumptions_mentions_the_recorder_and_one_shot_playback() -> None:
    result = runner.invoke(app, ["assumptions"])
    assert result.exit_code == 0
    assert "384 GB" in result.stdout
    assert "one-shot" in result.stdout


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "1.0.0" in result.stdout


def test_missing_file_exits(tmp_path: object) -> None:
    from pathlib import Path

    folder = tmp_path if isinstance(tmp_path, Path) else Path(".")
    result = runner.invoke(app, ["summary", str(folder / "missing.json")])
    assert result.exit_code == 1
    assert "not a file" in result.stderr


def test_bad_json_exits(tmp_path: object) -> None:
    from pathlib import Path

    folder = tmp_path if isinstance(tmp_path, Path) else Path(".")
    path = folder / "bad.json"
    path.write_text("{", encoding="utf-8")
    result = runner.invoke(app, ["summary", str(path)])
    assert result.exit_code == 1


def test_wrong_schema_exits(tmp_path: object) -> None:
    from pathlib import Path

    folder = tmp_path if isinstance(tmp_path, Path) else Path(".")
    path = folder / "schema.json"
    path.write_text(json.dumps({"schema_version": "9.9.9"}), encoding="utf-8")
    result = runner.invoke(app, ["summary", str(path)])
    assert result.exit_code == 1
    assert "schema_version" in result.stderr


def test_empty_timeline_renders() -> None:
    empty = CanonicalDataset(
        schema_version="1.1.0",
        kind="merged_timeline",
        generated_at=datetime(2027, 1, 19, 12, tzinfo=UTC),
        sources=[],
        satellites=[],
        ground_stations=[],
        contacts=[],
        link_events=[],
        overlaps=[],
        issues=[],
    )
    document = build_replay(empty)
    assert document.incidents == []
    assert document.headlines.accounted_loss_bytes == 0
    page = render_page(document)
    assert "No incidents" in page
    assert "No contacts" in page
