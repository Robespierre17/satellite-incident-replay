"""Recorder bounds: a dump the model cannot supply, and a disk that fills."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sire.recorder import Dump, project, simulate
from sire.schedule import free_sibling
from tests.helpers import at, contact, dataset, station


def test_executed_dump_bigger_than_the_fill_is_a_deficit() -> None:
    start = datetime(2027, 1, 18, tzinfo=UTC)
    simulation = simulate(
        start=start,
        stop=start + timedelta(hours=2),
        dumps=[Dump(start + timedelta(minutes=30), "group", 1_000_000_000, True)],
        phase_seconds=10_000,
        capacity=1_000,
        imaging_rate_bps=0,
        collect_seconds=1,
        initial_bytes=10,
    )
    assert simulation.deficits == ("group",)
    assert simulation.peak_bytes == 10


def test_imaging_stops_at_capacity() -> None:
    start = datetime(2027, 1, 18, tzinfo=UTC)
    simulation = simulate(
        start=start,
        stop=start + timedelta(hours=2),
        dumps=[],
        phase_seconds=0,
        capacity=1_000,
        imaging_rate_bps=400_000_000,
        collect_seconds=3_600,
        initial_bytes=0,
    )
    assert simulation.clipped
    assert simulation.peak_bytes == 1_000


def test_a_free_sibling_dish_is_rejected_when_it_is_busy() -> None:
    busy = contact(
        id="ksat:busy",
        provider_contact_id="busy",
        ground_station_id="gs:troll:tr-4",
        planned_aos=at(5, 10),
        planned_los=at(5, 20),
    )
    stations = [station("gs:troll:tr-3", "TR-3"), station("gs:troll:tr-4", "TR-4")]
    blocked = dataset([busy], stations)
    assert free_sibling(blocked, "gs:troll:tr-3", at(5, 15), at(5, 25)) is None
    idle = dataset([], stations)
    sibling = free_sibling(idle, "gs:troll:tr-3", at(5, 15), at(5, 25))
    assert sibling is not None
    assert sibling.antenna == "TR-4"


def test_project_on_no_payload_passes_is_empty() -> None:
    assert project([], at(0), at(1)) == {}
