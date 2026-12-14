"""Local-time check for the transcribed Europe/Oslo row.

January is standard time. A fault is an ambiguous fall-back wall time or a
wall time that does not exist because the clocks sprang forward.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from gsda.models import CanonicalDataset

from sire.formatutil import stamp
from sire.load import LocalTimeRow, load_local_time_notes
from sire.models import Check


def _matching_instants(naive: datetime, zone: ZoneInfo) -> list[datetime]:
    """UTC instants whose wall clock in ``zone`` is ``naive``.

    A spring-forward gap produces none. A fall-back hour produces two.
    """
    found: list[datetime] = []
    for fold in (0, 1):
        aware = naive.replace(tzinfo=zone, fold=fold)
        utc = aware.astimezone(UTC)
        back = utc.astimezone(zone).replace(tzinfo=None)
        if back == naive:
            found.append(utc)
    return found


def classify_wall_time(naive: datetime, zone: ZoneInfo) -> str:
    """Return ``ok``, ``ambiguous``, or ``nonexistent``."""
    if naive.tzinfo is not None:
        raise ValueError("wall time must be naive")
    instants = {item.timestamp() for item in _matching_instants(naive, zone)}
    if not instants:
        return "nonexistent"
    if len(instants) > 1:
        return "ambiguous"
    return "ok"


def wall_to_utc(naive: datetime, zone: ZoneInfo) -> datetime:
    """UTC instant of an unambiguous wall time."""
    matches = _matching_instants(naive, zone)
    instants = {item.timestamp(): item for item in matches}
    if len(instants) != 1:
        raise ValueError(f"{naive.isoformat()} is {classify_wall_time(naive, zone)} in {zone.key}")
    return next(iter(instants.values()))


def _parse_wall(text: str) -> datetime:
    return datetime.fromisoformat(text)


def local_time_check(dataset: CanonicalDataset) -> Check:
    """Compare the bundled local-time notes with the canonical UTC contacts."""
    notes = load_local_time_notes()
    by_id = {contact.id: contact for contact in dataset.contacts}
    problems: list[str] = []
    checked = 0
    for row in notes.rows:
        contact = by_id.get(row.contact_id)
        if contact is None:
            continue
        checked += 1
        problems.extend(_check_row(row, contact.planned_aos, contact.planned_los))
    if checked == 0:
        return Check(
            id="local-time",
            title="Local time and DST",
            status="clear",
            detail=(
                "The bundled Europe/Oslo note is not in this timeline. "
                "There is no wall time here to test for a DST fold."
            ),
        )
    if problems:
        return Check(
            id="local-time",
            title="Local time and DST",
            status="watch",
            detail=" ".join(problems),
        )
    return Check(
        id="local-time",
        title="Local time and DST",
        status="clear",
        detail=(
            f"{checked} portal row was stored as Europe/Oslo wall time and matches the "
            "UTC contact. The wall time is unambiguous, so it is not a DST fold. "
            "Europe/Oslo does not transition during 18-24 Jan 2027."
        ),
    )


def _check_row(row: LocalTimeRow, aos: datetime, los: datetime) -> list[str]:
    try:
        zone = ZoneInfo(row.time_zone)
    except ZoneInfoNotFoundError:
        return [f"{row.contact_id} names an unknown time zone {row.time_zone}."]
    problems: list[str] = []
    for label, text, expected in (
        ("AOS", row.aos, aos),
        ("LOS", row.los, los),
    ):
        naive = _parse_wall(text)
        kind = classify_wall_time(naive, zone)
        if kind != "ok":
            problems.append(f"{row.contact_id} {label} {text} is {kind} in {row.time_zone}.")
            continue
        converted = wall_to_utc(naive, zone)
        if converted != expected.astimezone(UTC):
            problems.append(
                f"{row.contact_id} {label} {text} {row.time_zone} converts to "
                f"{stamp(converted)}, and the timeline has {stamp(expected)}."
            )
    return problems
