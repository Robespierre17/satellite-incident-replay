"""Checks that are not incidents: clock, recorder, safe mode."""

from __future__ import annotations

import itertools

from gsda.models import CanonicalDataset, ContactStatus

from sire.assumptions import (
    RECORDER_WATCH_RATIO,
    SAFE_MODE_GAP_ORBITS,
    SSR_CAPACITY_BYTES,
    period_seconds,
)
from sire.facts import PassGroup, timeline_span
from sire.formatutil import gb, human_delay
from sire.models import Check, CheckStatus
from sire.recorder import Simulation, pessimistic_withhold, project

_EXECUTED = frozenset({ContactStatus.COMPLETED, ContactStatus.PARTIAL, ContactStatus.FAILED})


def recorder_check(dataset: CanonicalDataset, groups: list[PassGroup]) -> Check:
    """Project the SSR twice: schedule as written, then with open conflicts undrained."""
    span = timeline_span(dataset)
    if span is None or not groups:
        return Check(
            id="recorder",
            title="Payload recorder",
            status="clear",
            detail="No contacts to anchor a recorder projection.",
        )
    start, stop = span
    baseline = project(groups, start, stop)
    stress = project(groups, start, stop, pessimistic_withhold(dataset, groups))
    peak = _peak_ratio(baseline)
    stress_peak = _peak_ratio(stress)
    lowest = _min_ratio(baseline)
    deficits = [
        group_id
        for simulation in (*baseline.values(), *stress.values())
        for group_id in simulation.deficits
    ]
    metrics = {
        "peak_ratio": peak,
        "stress_peak_ratio": stress_peak,
        "min_ratio": lowest,
        "capacity_bytes": float(SSR_CAPACITY_BYTES),
    }
    if deficits:
        return Check(
            id="recorder",
            title="Payload recorder",
            status="watch",
            detail=(
                "The projection cannot supply an executed playback "
                f"({', '.join(sorted(set(deficits)))}). Storage-full is not the finding; "
                "the model is short of bytes."
            ),
            metrics=metrics,
        )
    status: CheckStatus = "clear" if max(peak, stress_peak) < RECORDER_WATCH_RATIO else "watch"
    return Check(
        id="recorder",
        title="Payload recorder",
        status=status,
        detail=(
            f"Synthesized fill peaks at {peak:.0%} of {gb(SSR_CAPACITY_BYTES)} "
            f"and bottoms at {lowest:.0%}. "
            f"Dropping the open conflicts (the stress case) peaks at {stress_peak:.0%}. "
            "Storage-full does not explain the partial passes. "
            "The trace assumes every scheduled playback happens, and the imaging rate "
            "is an assumption, not a telemetered value."
        ),
        metrics=metrics,
    )


def safe_mode_check(dataset: CanonicalDataset) -> Check:
    """Safe mode would show up as a reason or a multi-orbit silence."""
    text = " ".join(contact.failure_reason or "" for contact in dataset.contacts).casefold()
    if "safe mode" in text or "safemode" in text:
        return Check(
            id="safe-mode",
            title="Safe mode",
            status="watch",
            detail="A contact reason mentions safe mode.",
        )
    executed = [contact for contact in dataset.contacts if contact.status in _EXECUTED]
    if not executed:
        return Check(
            id="safe-mode",
            title="Safe mode",
            status="clear",
            detail=(
                "No contact has an execution status, and no reason mentions safe mode. "
                "That does not prove the bus stayed in nominal mode."
            ),
        )
    limit = SAFE_MODE_GAP_ORBITS * period_seconds()
    worst_sat = ""
    worst = 0.0
    for satellite in {contact.satellite_id for contact in executed}:
        moments = sorted(
            contact.planned_aos for contact in executed if contact.satellite_id == satellite
        )
        gaps = ((later - earlier).total_seconds() for earlier, later in itertools.pairwise(moments))
        gap = max(gaps, default=0.0)
        if gap > worst:
            worst = gap
            worst_sat = satellite
    name = next(
        (satellite.name for satellite in dataset.satellites if satellite.id == worst_sat),
        worst_sat,
    )
    if worst > limit:
        return Check(
            id="safe-mode",
            title="Safe mode",
            status="watch",
            detail=(
                f"{name} has {human_delay(worst)} between executed contacts, "
                f"longer than {SAFE_MODE_GAP_ORBITS:.0f} orbits. "
                "That is long enough to ask whether the bus was in safe mode."
            ),
            metrics={"max_gap_seconds": worst},
        )
    return Check(
        id="safe-mode",
        title="Safe mode",
        status="clear",
        detail=(
            "No reason mentions safe mode. "
            f"The longest gap between executed contacts is {human_delay(worst)} on {name}, "
            "inside three orbits. Both buses kept taking contacts through the failures."
        ),
        metrics={"max_gap_seconds": worst},
    )


def _peak_ratio(projected: dict[str, Simulation]) -> float:
    peaks = [simulation.peak_bytes / SSR_CAPACITY_BYTES for simulation in projected.values()]
    return max(peaks, default=0.0)


def _min_ratio(projected: dict[str, Simulation]) -> float:
    lows = [simulation.min_bytes / SSR_CAPACITY_BYTES for simulation in projected.values()]
    return min(lows, default=0.0)
