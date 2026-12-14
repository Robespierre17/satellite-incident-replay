"""The Helios week is the acceptance test: gsda's numbers, and what they mean."""

from __future__ import annotations

from pathlib import Path

from gsda.summary import summarize

from sire.facts import total_accounted_loss
from sire.load import load_timeline
from sire.models import dump_replay
from sire.page import render_page
from sire.replay import build_replay

EXPECTED_LINES = [
    "8 Svalbard passes booked on two networks (paid twice)",
    "3 Punta Arenas passes booked on two networks (paid twice)",
    "1 committed pass collides with maintenance",
    "25.33 GB of downlink lost to failed or partial passes",
    "8 minutes of station conflict",
]


def test_vendored_week_matches_gsda_summary() -> None:
    dataset = load_timeline()
    assert dataset.schema_version == "1.1.0"
    assert len(dataset.contacts) == 483
    assert summarize(dataset) == EXPECTED_LINES


def test_replay_keeps_the_headline_and_splits_the_loss() -> None:
    dataset = load_timeline()
    document = build_replay(dataset)
    assert document.gsda_lines == EXPECTED_LINES
    assert document.headlines.double_booked_passes == 11
    assert document.headlines.maintenance_collisions == 1
    assert document.headlines.conflict_seconds == 482
    assert f"{document.headlines.accounted_loss_bytes / 1e9:.2f}" == "25.33"
    assert document.headlines.accounted_loss_bytes == total_accounted_loss(dataset)
    assert f"{document.headlines.physical_loss_bytes / 1e9:.2f}" == "3.21"
    accounted = sum(incident.impact.accounted_loss_bytes for incident in document.incidents)
    assert accounted == document.headlines.accounted_loss_bytes
    assert "3.21 GB of the 25.33 GB" in document.findings[0].text
    assert "22.12 GB" in document.findings[0].text


def test_each_failure_mode_is_one_incident() -> None:
    document = build_replay(load_timeline())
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
    duplicate = by_kind["duplicate_booking"]
    assert duplicate.impact.double_booked_passes == 11
    assert duplicate.impact.double_booked_open == 6
    disagreement = by_kind["status_disagreement"]
    assert disagreement.impact.physical_loss_bytes == 0
    assert disagreement.impact.accounted_loss_bytes == 22_120_000_000
    assert disagreement.impact.recovered_bytes > 21e9
    assert disagreement.causal_parent == duplicate.id
    assert disagreement.impact.product_late_seconds > 20 * 3600
    shortfall = by_kind["playback_shortfall"]
    assert "ksat:KS-20270118T053657-TROLL-2" in shortfall.evidence
    assert "ksat:KS-20270118T183250-TROLL-2" in shortfall.evidence
    assert shortfall.impact.physical_loss_bytes == shortfall.impact.accounted_loss_bytes
    assert "90.0 s" in shortfall.root_cause
    assert "81.1 s" in shortfall.root_cause
    maintenance = by_kind["maintenance_collision"]
    assert maintenance.impact.overlap_seconds == 84
    assert maintenance.impact.physical_overlap_seconds == 22
    assert maintenance.impact.accounted_loss_bytes == 0
    antenna = by_kind["antenna_conflict"]
    assert antenna.impact.overlap_seconds == 482
    assert antenna.severity == "open"
    assert "TR-4" in antenna.fix
    assert antenna.impact.at_risk_bytes > 11e9
    handover = by_kind["handover"]
    assert len(handover.lines) == 18
    assert handover.impact.accounted_loss_bytes == 0
    assert handover.impact.at_risk_bytes > 0
    mask = by_kind["mask_reject"]
    assert mask.impact.accounted_loss_bytes == 0
    assert "3.2" in mask.summary


def test_checks_rule_out_storage_full_safe_mode_and_dst() -> None:
    document = build_replay(load_timeline())
    checks = {item.id: item for item in document.checks}
    assert checks["local-time"].status == "clear"
    assert checks["recorder"].status == "clear"
    assert checks["recorder"].metrics["peak_ratio"] < 0.85
    assert checks["recorder"].metrics["stress_peak_ratio"] < 0.98
    assert checks["recorder"].metrics["min_ratio"] > 0
    assert checks["safe-mode"].status == "clear"
    assert document.recorder


def test_page_is_self_contained_and_stable() -> None:
    document = build_replay(load_timeline())
    page = render_page(document)
    assert page == render_page(document)
    assert dump_replay(document) == dump_replay(build_replay(load_timeline()))
    assert '<meta name="viewport"' in page
    assert "25.33 GB of downlink lost to failed or partial passes" in page
    assert "<script" not in page.lower()
    assert "http://" not in page
    assert "https://" not in page
    assert 'id="INC-' in page


def test_readme_leads_with_the_screenshot() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")
    assert readme.splitlines()[0] == "![Helios week replay](examples/replay.png)"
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
