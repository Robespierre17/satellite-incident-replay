"""Replay document. Times serialize as UTC with a Z suffix."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

IncidentKind = Literal[
    "duplicate_booking",
    "status_disagreement",
    "playback_shortfall",
    "maintenance_collision",
    "antenna_conflict",
    "mask_reject",
    "handover",
]
Severity = Literal["open", "closed"]
CheckStatus = Literal["clear", "watch"]


def _dump_utc(value: datetime) -> str:
    utc = value.astimezone(UTC)
    text = utc.isoformat(timespec="microseconds" if utc.microsecond else "seconds")
    return text.replace("+00:00", "Z")


UtcDateTime = Annotated[datetime, PlainSerializer(_dump_utc, return_type=str, when_used="json")]


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Impact(ApiModel):
    """Numbers a report can be checked against. Bytes are decimal."""

    accounted_loss_bytes: float = 0.0
    physical_loss_bytes: float = 0.0
    recovered_bytes: float = 0.0
    at_risk_bytes: float = 0.0
    overlap_seconds: float = 0.0
    physical_overlap_seconds: float = 0.0
    double_booked_passes: int = 0
    double_booked_open: int = 0
    product_late_seconds: float = 0.0


class TimelineEntry(ApiModel):
    at: UtcDateTime
    text: str
    synthesized: bool = False


class Incident(ApiModel):
    id: str
    kind: IncidentKind
    severity: Severity
    title: str
    summary: str
    started_at: UtcDateTime
    ended_at: UtcDateTime
    satellites: list[str]
    root_cause: str
    contributing_factors: list[str]
    impact_prose: str
    fix: str
    impact: Impact
    timeline: list[TimelineEntry]
    lines: list[str] = Field(default_factory=list)
    line_heading: str | None = None
    secondary_lines: list[str] = Field(default_factory=list)
    secondary_heading: str | None = None
    evidence: list[str] = Field(default_factory=list)
    causal_parent: str | None = None


class Check(ApiModel):
    id: str
    title: str
    status: CheckStatus
    detail: str
    metrics: dict[str, float] = Field(default_factory=dict)


class Finding(ApiModel):
    text: str
    href: str | None = None


class ReplayEvent(ApiModel):
    at: UtcDateTime
    text: str
    incident_id: str | None = None
    synthesized: bool = False


class DayTally(ApiModel):
    day: str
    label: str
    physical_passes: int
    failed_reports: int
    partial_reports: int
    payload_received_bytes: float
    conflict_seconds: float


class RecorderSample(ApiModel):
    satellite_id: str
    name: str
    at: UtcDateTime
    fill_bytes: float


class HeadlineNumbers(ApiModel):
    double_booked_passes: int
    maintenance_collisions: int
    accounted_loss_bytes: float
    conflict_seconds: float
    physical_loss_bytes: float


class ReplayDocument(ApiModel):
    """One deterministic replay of a canonical gsda timeline."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    source_schema_version: str
    source_kind: str
    source_generated_at: UtcDateTime
    operator: str
    gsda_commit: str
    gsda_version: str
    gsda_lines: list[str]
    headlines: HeadlineNumbers
    findings: list[Finding]
    incidents: list[Incident]
    checks: list[Check]
    events: list[ReplayEvent]
    days: list[DayTally]
    recorder: list[RecorderSample]
    recorder_capacity_bytes: float
    assumptions: list[str]


def dump_replay(document: ReplayDocument) -> str:
    """JSON text. Optional nulls are omitted so the file stays stable."""
    return document.model_dump_json(indent=2, exclude_none=True) + "\n"
