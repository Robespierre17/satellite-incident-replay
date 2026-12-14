"""Whether another aperture at the same site can take a moved pass."""

from __future__ import annotations

from datetime import datetime, timedelta

from gsda.models import CanonicalDataset, ContactStatus, GroundStation
from gsda.sites import same_physical_site

from sire.assumptions import SETUP_SECONDS, TEARDOWN_SECONDS

_IGNORED = frozenset({ContactStatus.CANCELLED, ContactStatus.FAILED_TO_SCHEDULE})


def free_sibling(
    dataset: CanonicalDataset,
    station_id: str,
    start: datetime,
    end: datetime,
    *,
    setup_seconds: float = SETUP_SECONDS,
    teardown_seconds: float = TEARDOWN_SECONDS,
) -> GroundStation | None:
    """An idle aperture on the same network and physical site.

    The idle test covers setup before ``start`` and teardown after ``end``.
    The aperture the pass is already on is not a candidate.
    """
    stations = {station.id: station for station in dataset.ground_stations}
    current = stations.get(station_id)
    if current is None:
        return None
    window_start = start - timedelta(seconds=setup_seconds)
    window_end = end + timedelta(seconds=teardown_seconds)
    candidates = [
        station
        for station in dataset.ground_stations
        if station.id != station_id
        and station.network == current.network
        and same_physical_site(station, current)
    ]
    candidates.sort(key=lambda station: station.id)
    for station in candidates:
        if _idle(dataset, station.id, window_start, window_end):
            return station
    return None


def _idle(dataset: CanonicalDataset, station_id: str, start: datetime, end: datetime) -> bool:
    for contact in dataset.contacts:
        if contact.ground_station_id != station_id or contact.status in _IGNORED:
            continue
        if contact.planned_aos < end and contact.planned_los > start:
            return False
    return True
