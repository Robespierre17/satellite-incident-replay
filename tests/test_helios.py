"""The Helios week is the acceptance test: gsda's numbers, and what they mean."""

from __future__ import annotations

from pathlib import Path

from gsda.models import ContactStatus, OverlapDisposition, OverlapKind
from gsda.summary import summarize

from sire.assumptions import (
    MIN_LOCKED_EB_N0_DB,
    NOMINAL_PLAYBACK_FRACTION,
    ONE_SHOT_PLAYBACK,
    PLAN_PROVIDER,
)
from sire.facts import build_groups, physical_report, total_accounted_loss
from sire.formatutil import gb
from sire.load import load_timeline
from sire.models import dump_replay
from sire.page import render_page
from sire.replay import build_replay


def test_vendored_week_matches_gsda_summary() -> None:
    dataset = load_timeline()
    assert dataset.schema_version == "1.1.0"
    assert len(dataset.contacts) == len(load_timeline().contacts)
    assert summarize(dataset) == build_replay(dataset).gsda_lines
    loss = next(line for line in summarize(dataset) if "downlink lost" in line)
    assert loss in build_replay(dataset).gsda_lines


def test_paid_twice_is_commercial_and_above_the_booking_minimum() -> None:
    dataset = load_timeline()
    groups = build_groups(dataset)
    paid = [group for group in groups if group.double_booked()]
    plans = [group for group in groups if group.plan_matched()]
    low = [group for group in groups if group.commercial_pair() and group.below_booking_minimum()]
    document = build_replay(dataset)
    duplicate = next(item for item in document.incidents if item.kind == "duplicate_booking")
    assert document.headlines.double_booked_passes == len(paid)
    assert duplicate.impact.double_booked_passes == len(paid)
    assert duplicate.impact.double_booked_open == sum(not group.executed() for group in paid)
    assert paid
    assert plans
    assert low
    for group in paid:
        assert PLAN_PROVIDER not in {member.provider for member in group.commercial_booked()}
        assert not group.below_booking_minimum()
    for group in plans:
        assert PLAN_PROVIDER in {member.provider for member in group.booked_members()}
        assert not group.double_booked()
    for group in low:
        report = physical_report(group)
        assert report.below_booking_minimum()
        assert report.contact_id not in {
            contact_id for item in paid for contact_id in item.contact_ids
        }
    assert "no cost" in duplicate.summary or "no second cost" in duplicate.summary
    assert len(duplicate.secondary_lines) == len(plans)


def test_actually_missing_is_the_shortfall_below_nominal() -> None:
    dataset = load_timeline()
    groups = build_groups(dataset)
    holes = []
    for group in groups:
        for member in group.lost_members():
            if member.status != ContactStatus.PARTIAL.value:
                continue
            nominal = NOMINAL_PLAYBACK_FRACTION * member.capacity_bytes()
            received = float(member.volume_bytes or 0)
            holes.append(max(0.0, nominal - received))
            assert member.physical_loss() == holes[-1]
            assert member.physical_loss() < member.accounted_loss()
    document = build_replay(dataset)
    shortfall = next(item for item in document.incidents if item.kind == "playback_shortfall")
    expected = sum(holes) if ONE_SHOT_PLAYBACK else 0.0
    assert shortfall.impact.physical_loss_bytes == expected
    assert document.headlines.physical_loss_bytes == expected
    assert document.headlines.accounted_loss_bytes == total_accounted_loss(dataset)
    assert shortfall.impact.accounted_loss_bytes > shortfall.impact.physical_loss_bytes
    for member, _group in (
        (member, group)
        for group in groups
        for member in group.lost_members()
        if member.status == ContactStatus.PARTIAL.value
    ):
        label = f"{member.hole_seconds():.1f} s"
        blob = shortfall.root_cause + " " + " ".join(entry.text for entry in shortfall.timeline)
        assert label in blob
    lede = document.findings[0].text
    assert lede.startswith(f"Headline: {gb(document.headlines.accounted_loss_bytes)} lost.")
    assert f"Actually missing: {gb(expected)}" in lede
    assert "one pass reported twice" in lede


def test_each_failure_mode_is_one_incident() -> None:
    dataset = load_timeline()
    document = build_replay(dataset)
    groups = build_groups(dataset)
    by_kind = {incident.kind: incident for incident in document.incidents}
    assert set(by_kind) == {
        "duplicate_booking",
        "status_disagreement",
        "playback_shortfall",
        "maintenance_collision",
        "antenna_conflict",
        "mask_reject",
        "handover",
    }
    disagreement = by_kind["status_disagreement"]
    recovered = next(
        group.received_bytes() or 0
        for group in groups
        if any(member.contact_id in disagreement.evidence for member in group.lost_members())
    )
    accounted = sum(
        member.accounted_loss()
        for group in groups
        for member in group.lost_members()
        if member.contact_id in disagreement.evidence
    )
    assert disagreement.impact.physical_loss_bytes == 0
    assert disagreement.impact.accounted_loss_bytes == accounted
    assert disagreement.impact.recovered_bytes == float(recovered)
    assert disagreement.causal_parent == by_kind["duplicate_booking"].id
    assert "mission-profile" in disagreement.root_cause or "pointing" in disagreement.root_cause
    assert "does not illuminate" not in disagreement.root_cause
    assert "other aperture" not in disagreement.root_cause
    maintenance = by_kind["maintenance_collision"]
    outage = dataset.station_outages[0]
    cited = set(maintenance.evidence)
    matched = next(
        group for group in groups if any(member.contact_id in cited for member in group.members)
    )
    physical = physical_report(matched)
    overlap_s = next(
        overlap.overlap_seconds
        for overlap in dataset.overlaps
        if overlap.kind is OverlapKind.OUTAGE_COLLISION
    )
    start = max(physical.aos, outage.start)
    end = min(physical.los, outage.end)
    assert maintenance.impact.overlap_seconds == overlap_s
    assert maintenance.impact.physical_overlap_seconds == max(0.0, (end - start).total_seconds())
    assert "stale" in maintenance.root_cause
    antenna = by_kind["antenna_conflict"]
    station_seconds = sum(
        overlap.overlap_seconds
        for overlap in dataset.overlaps
        if overlap.kind is OverlapKind.STATION_CONFLICT
        and overlap.disposition is OverlapDisposition.CONFLICT
    )
    assert antenna.impact.overlap_seconds == station_seconds
    assert document.headlines.conflict_seconds == station_seconds
    assert "TR-4" in antenna.fix
    handover = by_kind["handover"]
    handovers = [
        overlap
        for overlap in dataset.overlaps
        if overlap.kind is OverlapKind.SAME_SPACECRAFT
        and overlap.disposition is OverlapDisposition.CONFLICT
    ]
    assert len(handover.lines) == len(handovers)
    assert "upper bound" in handover.summary
    assert "isoflux" in handover.root_cause
    assert handover.impact.at_risk_bytes > 0
    mask = by_kind["mask_reject"]
    assert mask.impact.accounted_loss_bytes == 0
    masked = next(
        member for group in groups for member in group.members if member.category == "mask"
    )
    assert f"{masked.elevation:.1f}" in mask.summary


def test_checks_rule_out_storage_full_safe_mode_and_dst() -> None:
    document = build_replay(load_timeline())
    checks = {item.id: item for item in document.checks}
    assert checks["local-time"].status == "clear"
    assert checks["recorder"].status == "clear"
    assert checks["recorder"].metrics["peak_ratio"] < 0.85
    assert checks["recorder"].metrics["stress_peak_ratio"] < 0.98
    assert checks["recorder"].metrics["min_ratio"] > 0
    assert checks["safe-mode"].status == "clear"
    assert checks["link-samples"].status == "watch"
    assert checks["link-samples"].metrics["lowest_eb_n0_db"] < MIN_LOCKED_EB_N0_DB
    assert document.recorder


def test_page_is_self_contained_and_stable() -> None:
    document = build_replay(load_timeline())
    page = render_page(document)
    assert page == render_page(document)
    assert dump_replay(document) == dump_replay(build_replay(load_timeline()))
    assert '<meta name="viewport"' in page
    loss_line = next(line for line in document.gsda_lines if "downlink lost" in line)
    assert loss_line in page
    assert "actually missing" in page
    assert "90%" in page
    assert "station conflict" in page
    assert document.findings[0].text in page
    assert "<script" not in page.lower()
    assert "http://" not in page
    assert "https://" not in page
    assert 'id="INC-' in page


def test_readme_leads_with_the_screenshot() -> None:
    document = build_replay(load_timeline())
    readme = Path("README.md").read_text(encoding="utf-8")
    handover = next(item for item in document.incidents if item.kind == "handover")
    assert readme.splitlines()[0] == "![Helios week replay](examples/replay.png)"
    assert document.findings[0].text in readme
    assert f"{document.headlines.double_booked_passes} commercial" in readme
    assert gb(handover.impact.at_risk_bytes) in readme
    png = Path("examples/replay.png").read_bytes()
    assert png.startswith(b"\x89PNG")


def test_assumptions_doc_matches_the_code() -> None:
    from sire.assumptions import assumption_lines

    text = Path("docs/assumptions.md").read_text(encoding="utf-8")
    for line in assumption_lines():
        assert line in text


def test_checked_in_example_matches_the_replay() -> None:
    page = Path("examples/helios-replay.html").read_text(encoding="utf-8")
    assert page == render_page(build_replay(load_timeline()))
