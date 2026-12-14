"""Payload recorder projection.

Imaging is synthetic. Executed playback removes the bytes a provider reported.
Future playback removes the nominal fraction of the window. The projection is
there to test storage-full, not to claim a telemetered fill level.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from gsda.models import CanonicalDataset, OverlapKind

from sire.assumptions import (
    COLLECT_SECONDS,
    IMAGING_RATE_BPS,
    INITIAL_FILL_FRACTION,
    MEAN_MOTION_REV_PER_DAY,
    NOMINAL_PLAYBACK_FRACTION,
    PHASE_DEG_BY_NAME,
    SSR_CAPACITY_BYTES,
    period_seconds,
)
from sire.facts import PassGroup, conflicts, index_groups
from sire.models import RecorderSample


@dataclass(frozen=True)
class Dump:
    """Bytes leaving the recorder at AOS. The real drain is spread across the pass."""

    at: datetime
    group_id: str
    nbytes: float
    executed: bool


@dataclass(frozen=True)
class Simulation:
    samples: tuple[tuple[datetime, float], ...]
    peak_bytes: float
    min_bytes: float
    end_bytes: float
    clipped: bool
    deficits: tuple[str, ...]


def planned_bytes(group: PassGroup, fraction: float = NOMINAL_PLAYBACK_FRACTION) -> float:
    """Nominal future playback, before any withhold."""
    member = group.playback()
    if member is None or member.rate_bps is None:
        return 0.0
    return fraction * member.rate_bps * member.duration_s / 8.0


def drain_bytes(group: PassGroup, withhold: float) -> Dump | None:
    """The playback applied to this pass, or None when it is not payload."""
    member = group.playback()
    if member is None:
        return None
    if group.executed():
        amount = float(group.received_bytes() or 0)
        executed = True
    else:
        amount = max(0.0, planned_bytes(group) - withhold)
        executed = False
    if amount <= 0.0 and not executed:
        return None
    return Dump(at=member.aos, group_id=group.group_id, nbytes=amount, executed=executed)


def pessimistic_withhold(dataset: CanonicalDataset, groups: list[PassGroup]) -> dict[str, float]:
    """Bytes of future playback removed in the storage-full stress case.

    An open antenna conflict drops the whole lower-elevation pass. An open
    same-spacecraft overlap drops the overlap at the higher information rate.
    Executed passes are left alone: those bytes already moved.
    """
    by_contact = index_groups(groups)
    by_id = {group.group_id: group for group in groups}
    raw: dict[str, float] = {}

    def add(group: PassGroup, amount: float) -> None:
        if group.executed() or amount <= 0:
            return
        raw[group.group_id] = raw.get(group.group_id, 0.0) + amount

    for overlap in conflicts(dataset, OverlapKind.STATION_CONFLICT):
        loser = _lower_elevation(overlap.contact_ids, by_contact)
        if loser is None:
            continue
        add(loser, planned_bytes(loser))
    for overlap in conflicts(dataset, OverlapKind.SAME_SPACECRAFT):
        if len(overlap.contact_ids) != 2:
            continue
        left = by_contact.get(overlap.contact_ids[0])
        right = by_contact.get(overlap.contact_ids[1])
        if left is None or right is None or left.group_id == right.group_id:
            continue
        left_rate = _rate(left, overlap.contact_ids[0])
        right_rate = _rate(right, overlap.contact_ids[1])
        if left_rate > right_rate:
            target, rate_bps = left, left_rate
        elif right_rate > left_rate:
            target, rate_bps = right, right_rate
        else:
            lower = _lower_elevation(overlap.contact_ids, by_contact)
            target = lower if lower is not None else left
            rate_bps = max(left_rate, right_rate)
        add(target, overlap.overlap_seconds * rate_bps / 8.0)
    capped: dict[str, float] = {}
    for group_id, amount in raw.items():
        group = by_id[group_id]
        capped[group_id] = min(amount, planned_bytes(group))
    return capped


def project(
    groups: list[PassGroup],
    start: datetime,
    stop: datetime,
    withhold: dict[str, float] | None = None,
    *,
    capacity: float = SSR_CAPACITY_BYTES,
    imaging_rate_bps: float = IMAGING_RATE_BPS,
    collect_seconds: float = COLLECT_SECONDS,
    initial_fraction: float = INITIAL_FILL_FRACTION,
) -> dict[str, Simulation]:
    """Project one recorder per satellite present in ``groups``."""
    held = withhold or {}
    by_sat: dict[str, list[PassGroup]] = {}
    for group in groups:
        if group.playback() is None:
            continue
        by_sat.setdefault(group.satellite_id, []).append(group)
    projected: dict[str, Simulation] = {}
    for satellite_id, owned in by_sat.items():
        name = owned[0].satellite_name
        phase = PHASE_DEG_BY_NAME.get(name, 0.0) / 360.0 * period_seconds()
        dumps = [
            dump
            for group in owned
            if (dump := drain_bytes(group, held.get(group.group_id, 0.0))) is not None
        ]
        projected[satellite_id] = simulate(
            start=start,
            stop=stop,
            dumps=dumps,
            phase_seconds=phase,
            capacity=capacity,
            imaging_rate_bps=imaging_rate_bps,
            collect_seconds=collect_seconds,
            initial_bytes=capacity * initial_fraction,
        )
    return projected


def samples_from(
    projected: dict[str, Simulation],
    names: dict[str, str],
) -> list[RecorderSample]:
    """Flatten simulations into chart rows, ordered by time then spacecraft."""
    rows: list[RecorderSample] = []
    for satellite_id, simulation in projected.items():
        name = names.get(satellite_id, satellite_id)
        rows.extend(
            RecorderSample(
                satellite_id=satellite_id,
                name=name,
                at=moment,
                fill_bytes=fill,
            )
            for moment, fill in simulation.samples
        )
    rows.sort(key=lambda row: (row.at, row.satellite_id))
    return rows


def simulate(
    *,
    start: datetime,
    stop: datetime,
    dumps: list[Dump],
    phase_seconds: float,
    capacity: float,
    imaging_rate_bps: float,
    collect_seconds: float,
    initial_bytes: float,
) -> Simulation:
    """Step the fill from ``start`` to ``stop``.

    Imaging is applied up to the event time, then the event changes the mode
    or subtracts a dump. An executed dump larger than the fill is a deficit:
    the model cannot explain that contact. A future dump is capped at the fill.
    """
    events: list[tuple[datetime, int, str, Dump | None]] = []
    period = 86400.0 / MEAN_MOTION_REV_PER_DAY
    collect_at = start + timedelta(seconds=phase_seconds)
    index = 0
    while collect_at < stop:
        events.append((collect_at, 2, "img_on", None))
        off = collect_at + timedelta(seconds=collect_seconds)
        if off < stop:
            events.append((off, 0, "img_off", None))
        index += 1
        collect_at = start + timedelta(seconds=phase_seconds + index * period)
    for dump in dumps:
        if start <= dump.at < stop:
            events.append((dump.at, 1, "dump", dump))
    events.sort(key=lambda item: (item[0], item[1], item[3].group_id if item[3] else ""))

    fill = min(max(initial_bytes, 0.0), capacity)
    imaging = False
    cursor = start
    peak = fill
    lowest = fill
    clipped = False
    deficits: list[str] = []
    samples: list[tuple[datetime, float]] = [(start, fill)]

    def advance(moment: datetime) -> None:
        nonlocal fill, cursor, peak, lowest, clipped
        if moment < cursor:
            return
        elapsed = (moment - cursor).total_seconds()
        if imaging and elapsed > 0:
            incoming = imaging_rate_bps * elapsed / 8.0
            if fill + incoming >= capacity:
                clipped = True
                fill = capacity
            else:
                fill += incoming
        cursor = moment
        peak = max(peak, fill)
        lowest = min(lowest, fill)

    for moment, _order, kind, payload in events:
        advance(moment)
        if kind == "img_on":
            imaging = True
        elif kind == "img_off":
            imaging = False
        elif payload is not None:
            if payload.executed and payload.nbytes > fill + 1.0:
                deficits.append(payload.group_id)
                fill = 0.0
            else:
                fill = max(0.0, fill - min(payload.nbytes, fill))
            peak = max(peak, fill)
            lowest = min(lowest, fill)
        samples.append((moment, fill))
    advance(stop)
    samples.append((stop, fill))
    return Simulation(
        samples=tuple(samples),
        peak_bytes=peak,
        min_bytes=lowest,
        end_bytes=fill,
        clipped=clipped,
        deficits=tuple(deficits),
    )


def _rate(group: PassGroup, contact_id: str) -> float:
    for member in group.members:
        if member.contact_id == contact_id and member.rate_bps is not None:
            return member.rate_bps
    playback = group.playback()
    if playback is not None and playback.rate_bps is not None:
        return playback.rate_bps
    return 0.0


def _elevation(group: PassGroup, contact_id: str) -> float:
    for member in group.members:
        if member.contact_id == contact_id:
            if member.elevation is None:
                return -1.0
            return member.elevation
    return -1.0


def _lower_elevation(
    contact_ids: list[str],
    by_contact: dict[str, PassGroup],
) -> PassGroup | None:
    ranked: list[tuple[float, str, PassGroup]] = []
    for contact_id in contact_ids:
        group = by_contact.get(contact_id)
        if group is None:
            continue
        ranked.append((_elevation(group, contact_id), contact_id, group))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (item[0], item[1]))
    return ranked[0][2]
