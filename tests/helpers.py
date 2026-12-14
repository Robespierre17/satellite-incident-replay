"""Build small canonical datasets and stations for unit tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from gsda.models import (
    CanonicalDataset,
    Commitment,
    Contact,
    ContactStatus,
    GroundStation,
    WindowKind,
)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 18, hour, minute, tzinfo=UTC)


def contact(**overrides: object) -> Contact:
    base: dict[str, object] = {
        "id": "ksat:1",
        "provider": "ksat",
        "provider_contact_id": "1",
        "satellite_id": "norad:99901",
        "ground_station_id": "gs:troll:tr-3",
        "status": ContactStatus.SCHEDULED,
        "commitment": Commitment.COMMITTED,
        "window_kind": WindowKind.SCHEDULED_AOS,
        "planned_aos": at(5, 15),
        "planned_los": at(5, 25),
        "band": "X",
        "downlink_rate_bps": 150_000_000,
        "pass_group_id": "pass:1",
    }
    base.update(overrides)
    return Contact(**base)  # type: ignore[arg-type]


def station(station_id: str, antenna: str) -> GroundStation:
    return GroundStation(
        id=station_id,
        name="Troll",
        network="ksat",
        antenna=antenna,
        site_code="TROLL",
    )


def dataset(
    contacts: list[Contact] | None = None,
    stations: list[GroundStation] | None = None,
) -> CanonicalDataset:
    return CanonicalDataset(
        schema_version="1.1.0",
        kind="merged_timeline",
        generated_at=datetime(2027, 1, 19, 12, tzinfo=UTC),
        sources=[],
        satellites=[],
        ground_stations=stations or [],
        contacts=contacts or [],
        link_events=[],
        overlaps=[],
        issues=[],
    )


def later(moment: datetime, seconds: float) -> datetime:
    return moment + timedelta(seconds=seconds)
