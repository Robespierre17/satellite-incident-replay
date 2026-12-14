"""Assemble a replay document from a canonical timeline."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

import gsda
from gsda.models import CanonicalDataset, ContactStatus, OverlapDisposition, OverlapKind
from gsda.summary import summarize

from sire.assumptions import GSDA_COMMIT, SSR_CAPACITY_BYTES, assumption_lines
from sire.checks import link_sample_check, recorder_check, safe_mode_check
from sire.clock import local_time_check
from sire.facts import (
    PassGroup,
    build_groups,
    maintenance_collision_count,
    physical_report,
    station_conflict_seconds,
    timeline_span,
    total_accounted_loss,
)
from sire.formatutil import day_key, day_label, gb
from sire.incidents import build_incidents
from sire.models import (
    DayTally,
    Finding,
    HeadlineNumbers,
    Incident,
    RecorderSample,
    ReplayDocument,
    ReplayEvent,
)
from sire.recorder import project, samples_from

_KIND_ORDER = (
    "duplicate_booking",
    "status_disagreement",
    "playback_shortfall",
    "maintenance_collision",
    "antenna_conflict",
    "handover",
    "mask_reject",
)


def build_replay(dataset: CanonicalDataset) -> ReplayDocument:
    """Replay ``dataset``. The result depends only on the file and the assumptions."""
    groups = build_groups(dataset)
    incidents = build_incidents(dataset)
    accounted = total_accounted_loss(dataset)
    physical = sum(incident.impact.physical_loss_bytes for incident in incidents)
    headlines = HeadlineNumbers(
        double_booked_passes=sum(1 for group in groups if group.double_booked()),
        maintenance_collisions=maintenance_collision_count(dataset),
        accounted_loss_bytes=accounted,
        conflict_seconds=station_conflict_seconds(dataset),
        physical_loss_bytes=physical,
    )
    findings = _findings(headlines, incidents)
    checks = [
        local_time_check(dataset),
        recorder_check(dataset, groups),
        safe_mode_check(dataset),
        link_sample_check(dataset),
    ]
    events = [
        ReplayEvent(
            at=entry.at,
            text=entry.text,
            incident_id=incident.id,
            synthesized=entry.synthesized,
        )
        for incident in incidents
        for entry in incident.timeline
    ]
    events.sort(key=lambda event: (event.at, event.text))
    names = {satellite.id: satellite.name for satellite in dataset.satellites}
    recorder = _recorder_rows(dataset, groups, names)
    operator = next(
        (satellite.operator for satellite in dataset.satellites if satellite.operator),
        "Replay",
    )
    return ReplayDocument(
        source_schema_version=dataset.schema_version,
        source_kind=dataset.kind,
        source_generated_at=dataset.generated_at,
        operator=operator,
        gsda_commit=GSDA_COMMIT,
        gsda_version=gsda.__version__,
        gsda_lines=summarize(dataset),
        headlines=headlines,
        findings=findings,
        incidents=incidents,
        checks=checks,
        events=events,
        days=_days(dataset, groups),
        recorder=recorder,
        recorder_capacity_bytes=float(SSR_CAPACITY_BYTES),
        assumptions=assumption_lines(),
    )


def _findings(headlines: HeadlineNumbers, incidents: list[Incident]) -> list[Finding]:
    rows = [
        Finding(
            text=_lede(
                headlines.accounted_loss_bytes,
                headlines.physical_loss_bytes,
                incidents,
            )
        )
    ]
    by_kind: dict[str, list[Incident]] = defaultdict(list)
    for incident in incidents:
        by_kind[incident.kind].append(incident)
    for kind in _KIND_ORDER:
        for incident in by_kind.get(kind, []):
            rows.append(Finding(text=incident.summary, href=f"#{incident.id}"))
    return rows


def _lede(accounted: float, missing: float, incidents: list[Incident]) -> str:
    """The sentence at the top of the page. Accounted loss stays gsda's number."""
    if accounted <= 0:
        return "No failed or partial contact, so the accounted downlink loss is zero."
    short = next((item for item in incidents if item.kind == "playback_shortfall"), None)
    phrase = ""
    if short is not None and missing > 0:
        count = max(len(short.lines), 1)
        station = short.title.split(" on ")[-1] if " on " in short.title else short.title
        noun = "frame-sync hole" if "frame sync" in short.title.lower() else "playback hole"
        if count != 1:
            noun += "s"
        phrase = f" ({count} {noun} on {station})"
    disagreements = [
        item
        for item in incidents
        if item.kind == "status_disagreement"
        and item.impact.physical_loss_bytes == 0
        and item.impact.accounted_loss_bytes > 0
    ]
    if len(disagreements) == 1:
        rest = " The rest is one pass reported twice."
    elif disagreements:
        rest = " The rest was received on another report of the same passes."
    elif missing <= 0:
        rest = " Nothing in the archive is gone beyond a second report of the same pass."
    else:
        rest = ""
    return f"Headline: {gb(accounted)} lost. Actually missing: {gb(missing)}{phrase}.{rest}"


def _recorder_rows(
    dataset: CanonicalDataset,
    groups: list[PassGroup],
    names: dict[str, str],
) -> list[RecorderSample]:
    span = timeline_span(dataset)
    if span is None:
        return []
    start, stop = span
    projected = project(groups, start, stop)
    return samples_from(projected, names)


def _days(dataset: CanonicalDataset, groups: list[PassGroup]) -> list[DayTally]:
    physical: dict[str, int] = defaultdict(int)
    received: dict[str, float] = defaultdict(float)
    for group in groups:
        report = physical_report(group)
        key = day_key(report.aos)
        physical[key] += 1
        if group.playback() is not None and group.received_bytes():
            received[key] += float(group.received_bytes() or 0)
    failed: dict[str, int] = defaultdict(int)
    partial: dict[str, int] = defaultdict(int)
    for contact in dataset.contacts:
        key = day_key(contact.planned_aos)
        if contact.status is ContactStatus.FAILED:
            failed[key] += 1
        elif contact.status is ContactStatus.PARTIAL:
            partial[key] += 1
    conflict: dict[str, float] = defaultdict(float)
    for overlap in dataset.overlaps:
        if (
            overlap.kind is not OverlapKind.STATION_CONFLICT
            or overlap.disposition is not OverlapDisposition.CONFLICT
        ):
            continue
        conflict[day_key(overlap.start)] += overlap.overlap_seconds
    keys = sorted(set(physical) | set(failed) | set(partial) | set(conflict))
    tallies: list[DayTally] = []
    for key in keys:
        moment = datetime.fromisoformat(key).replace(tzinfo=UTC)
        tallies.append(
            DayTally(
                day=key,
                label=day_label(moment),
                physical_passes=physical[key],
                failed_reports=failed[key],
                partial_reports=partial[key],
                payload_received_bytes=received[key],
                conflict_seconds=conflict[key],
            )
        )
    return tallies
