"""DST classification, including folds that are not in the Helios week."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sire.clock import classify_wall_time, local_time_check, wall_to_utc
from sire.load import LocalTimeRow, load_timeline
from sire.replay import build_replay

OSLO = ZoneInfo("Europe/Oslo")


def test_january_wall_time_is_standard_time() -> None:
    naive = datetime(2027, 1, 18, 2, 47, 27)
    assert classify_wall_time(naive, OSLO) == "ok"
    assert wall_to_utc(naive, OSLO) == datetime(2027, 1, 18, 1, 47, 27, tzinfo=UTC)


def test_fall_back_is_ambiguous_and_spring_forward_does_not_exist() -> None:
    assert classify_wall_time(datetime(2027, 10, 31, 2, 30), OSLO) == "ambiguous"
    assert classify_wall_time(datetime(2027, 3, 28, 2, 30), OSLO) == "nonexistent"


def test_helios_oslo_row_matches_the_timeline() -> None:
    check = local_time_check(load_timeline())
    assert check.status == "clear"
    assert "unambiguous" in check.detail


def test_a_mismatched_wall_time_is_a_watch() -> None:
    from sire import clock

    row = LocalTimeRow(
        contact_id="ksat:1",
        time_zone="Europe/Oslo",
        aos="2027-01-18T02:47:27",
        los="2027-01-18T02:49:52",
    )
    problems = clock._check_row(
        row,
        datetime(2027, 1, 18, 2, 47, 27, tzinfo=UTC),
        datetime(2027, 1, 18, 1, 49, 52, tzinfo=UTC),
    )
    assert problems
    assert "02:47:27" in problems[0]


def test_unknown_zone_is_reported() -> None:
    from sire import clock

    row = LocalTimeRow(
        contact_id="ksat:1",
        time_zone="Not/AZone",
        aos="2027-01-18T02:47:27",
        los="2027-01-18T02:49:52",
    )
    problems = clock._check_row(
        row,
        datetime(2027, 1, 18, 1, 47, 27, tzinfo=UTC),
        datetime(2027, 1, 18, 1, 49, 52, tzinfo=UTC),
    )
    assert "unknown time zone" in problems[0]


def test_replay_clock_check_is_clear() -> None:
    document = build_replay(load_timeline())
    clock_check = next(item for item in document.checks if item.id == "local-time")
    assert clock_check.status == "clear"
