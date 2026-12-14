"""Load a canonical gsda timeline and the bundled local-time notes."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path

from gsda.models import CanonicalDataset
from gsda.service import load_dataset
from pydantic import BaseModel, ConfigDict, ValidationError

from sire.assumptions import GSDA_COMMIT


class LocalTimeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_id: str
    time_zone: str
    aos: str
    los: str


class LocalTimeFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    gsda_commit: str
    rows: list[LocalTimeRow]


def packaged_timeline_bytes() -> bytes:
    """The vendored Helios merged timeline."""
    return files("sire.data").joinpath("helios-merged-timeline.json").read_bytes()


def load_timeline(source: Path | None = None) -> CanonicalDataset:
    """Read a canonical JSON file, or the vendored Helios week when ``source`` is omitted."""
    if source is None:
        return load_dataset(packaged_timeline_bytes())
    return load_dataset(source)


def load_local_time_notes() -> LocalTimeFile:
    """Local-time rows transcribed from the gsda KSAT fixture.

    The canonical timeline is already UTC, so the wall clock only survives in
    this sidecar. The commit must match :data:`GSDA_COMMIT`.
    """
    raw = files("sire.data").joinpath("local_time_rows.json").read_text(encoding="utf-8")
    try:
        notes = LocalTimeFile.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError(f"local_time_rows.json is not usable: {exc}") from exc
    if notes.gsda_commit != GSDA_COMMIT:
        raise ValueError(
            f"local-time notes are from {notes.gsda_commit}, replay is pinned to {GSDA_COMMIT}"
        )
    return notes
