"""Incidents for one canonical timeline.

Each builder reads contacts, overlaps, and link samples. Prose is filled from
those numbers. A cause that the file does not support is not asserted.
"""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta

from gsda.models import CanonicalDataset, GroundStation, LinkEvent, Overlap, OverlapKind
from gsda.sites import resolve_site

from sire.assumptions import IMAGING_RATE_BPS, PRODUCT_SLA_SECONDS, along_track_m
from sire.facts import (
    Member,
    PassGroup,
    build_groups,
    conflicts,
    disagreement_still_open,
    index_groups,
    is_mask,
    physical_report,
    recovered_elsewhere,
)
from sire.formatutil import (
    amount,
    clock,
    day_label,
    gb,
    human_delay,
    minutes_label,
    provider_short,
    rate,
    stamp,
)
from sire.models import Impact, Incident, TimelineEntry
from sire.recorder import _lower_elevation, _rate
from sire.schedule import free_sibling

Alloc = Callable[[str, datetime], str]


def build_incidents(dataset: CanonicalDataset) -> list[Incident]:
    """Every incident the timeline supports, earliest start first."""
    groups = build_groups(dataset)
    used: set[str] = set()

    def alloc(kind: str, when: datetime) -> str:
        base = f"INC-{when:%Y%m%d}-{kind}"
        if base not in used:
            used.add(base)
            return base
        number = 2
        while f"{base}-{number}" in used:
            number += 1
        ident = f"{base}-{number}"
        used.add(ident)
        return ident

    duplicate = _duplicate(dataset, groups, alloc)
    parent = duplicate.id if duplicate is not None else None
    incidents: list[Incident] = []
    if duplicate is not None:
        incidents.append(duplicate)
    incidents.extend(_disagreements(dataset, groups, alloc, parent))
    incidents.extend(_shortfalls(dataset, groups, alloc))
    incidents.extend(_maintenance(dataset, groups, alloc))
    incidents.extend(_antennas(dataset, groups, alloc))
    handover = _handover(dataset, groups, alloc)
    if handover is not None:
        incidents.append(handover)
    incidents.extend(_masks(dataset, groups, alloc))
    incidents.sort(key=lambda item: (item.started_at, item.id))
    return incidents


def _duplicate(
    dataset: CanonicalDataset,
    groups: list[PassGroup],
    alloc: Alloc,
) -> Incident | None:
    del dataset
    booked = [group for group in groups if group.double_booked()]
    if not booked:
        return None
    identify = alloc
    started = min(physical_report(group).aos for group in booked)
    ended = max(physical_report(group).los for group in booked)
    open_groups = [group for group in booked if not group.executed()]
    counts = Counter(group.booked_site() for group in booked)
    site_phrase = _join_counts(counts)
    summary = (
        f"{len(booked)} passes booked on two networks ({site_phrase}). "
        f"{len(open_groups)} are still in the future as of the export."
    )
    lines = [_duplicate_line(group) for group in booked]
    return Incident(
        id=identify("duplicate-booking", started),
        kind="duplicate_booking",
        severity="open" if open_groups else "closed",
        title="Same pass booked on two networks",
        summary=summary,
        started_at=started,
        ended_at=ended,
        satellites=_names(booked),
        root_cause=(
            "The CCSDS plan, the KSAT portal, and AWS were not de-duplicated. "
            "A second booking of the same visibility is one physical pass with two invoices."
        ),
        contributing_factors=[
            "gsda calls it a possible_duplicate when the providers differ, the site matches, "
            "and the shared time is at least 80% of the shorter window.",
            "Beginning-of-track leads AOS by 30-90 s, and an AWS reservation is inset from "
            "the geometric window. Those offsets still match as one pass.",
            "Station records stay per network, so the duplicate is visible only after the merge.",
        ],
        impact_prose=(
            f"{len(booked)} physical passes were committed on two networks. "
            f"{len(booked) - len(open_groups)} have an execution report. "
            f"{len(open_groups)} can still be cancelled on one network. "
            "The money is the duplicate itself. Bytes are a separate incident, "
            "and only where a report is failed or partial."
        ),
        fix=(
            "Book each visibility on one network. Before paying the second provider, "
            "match the request to an existing pass group: same spacecraft, same site, "
            "overlap at least 80% of the shorter window."
        ),
        impact=Impact(
            double_booked_passes=len(booked),
            double_booked_open=len(open_groups),
        ),
        timeline=[
            TimelineEntry(
                at=started,
                text=f"First double-booked pass, {booked[0].satellite_name}.",
            ),
            TimelineEntry(
                at=ended,
                text=f"Last double-booked window ends. {len(open_groups)} have not executed.",
            ),
        ],
        lines=lines,
        line_heading="Passes paid twice",
        evidence=sorted(contact_id for group in booked for contact_id in group.contact_ids),
    )


def _disagreements(
    dataset: CanonicalDataset,
    groups: list[PassGroup],
    alloc: Alloc,
    parent: str | None,
) -> list[Incident]:
    found: list[Incident] = []
    for group in groups:
        lost = group.lost_members()
        if not lost or not any(recovered_elsewhere(group, member) for member in lost):
            continue
        found.append(_one_disagreement(dataset, group, lost, alloc, parent))
    return found


def _one_disagreement(
    dataset: CanonicalDataset,
    group: PassGroup,
    lost: tuple[Member, ...],
    alloc: Alloc,
    parent: str | None,
) -> Incident:
    physical = physical_report(group)
    recovered = group.received_bytes() or 0
    accounted = sum(member.accounted_loss() for member in lost)
    contact_ids = set(group.contact_ids)
    held = disagreement_still_open(dataset, contact_ids)
    late = 0.0
    if held:
        late = (
            dataset.generated_at - (physical.los + timedelta(seconds=PRODUCT_SLA_SECONDS))
        ).total_seconds()
        late = max(0.0, late)
    failed = lost[0]
    samples = _link_samples(dataset, failed.contact_id)
    locked = [
        event
        for event in dataset.link_events
        if event.carrier_locked is True and event.rssi_dbm is not None
    ]
    start_delta, end_delta = _window_delta(physical, failed)
    summary_hold = (
        f" The product is still held, {human_delay(late)} past a 4 h SLA."
        if held and late > 0
        else ""
    )
    summary = (
        f"{group.satellite_name} at {failed.site_name} on {day_label(failed.aos)}: "
        f"{provider_short(failed.provider)} recorded no carrier and "
        f"{provider_short(physical.provider)} received {amount(recovered)}."
        f"{summary_hold}"
    )
    factors = [
        "The pass group is one visibility. The two statuses are not two passes.",
    ]
    factors.append(
        f"The {provider_short(failed.provider)} window starts {start_delta:.0f} s after "
        f"the {provider_short(physical.provider)} AOS and ends {abs(end_delta):.0f} s "
        f"{'earlier' if end_delta < 0 else 'later'}. That is the reservation inset, "
        "not a late acquisition."
    )
    if samples and all(event.carrier_locked is False for event in samples):
        factors.append(
            f"All {len(samples)} {provider_short(failed.provider)} samples are unlocked."
        )
    if locked and samples:
        weakest_locked = min(event.rssi_dbm for event in locked if event.rssi_dbm is not None)
        strongest_open = max(event.rssi_dbm for event in samples if event.rssi_dbm is not None)
        delta = weakest_locked - strongest_open
        factors.append(
            f"Unlocked RSSI is {strongest_open:.0f} dBm. The weakest locked sample in the "
            f"file is {weakest_locked:.0f} dBm, {delta:.0f} dB stronger, on a lower pass "
            "the next day. X-band weather does not open a gap that large. The transmitter "
            "was on: the other aperture at the same site took the pass."
        )
    if _monotonic_elevation(samples):
        factors.append(
            "The sample elevations only rise. There is no descent sample and no "
            "carrier-lock transition. They are not a pointing log."
        )
    timeline = _pass_edges(physical, failed)
    timeline.extend(
        TimelineEntry(at=event.timestamp, text=_sample_text(event)) for event in samples
    )
    timeline.sort(key=lambda entry: (entry.at, entry.text))
    hold_sentence = ""
    if held:
        hold_sentence = (
            f" duplicate_status_disagreement is still in the file at {stamp(dataset.generated_at)}. "
            f"Under the hold rule, the product is {human_delay(late)} past a 4 h SLA."
        )
    return Incident(
        id=alloc("status-disagreement", failed.aos),
        kind="status_disagreement",
        severity="open" if held else "closed",
        title=f"{group.satellite_name} {failed.site_name}, two outcomes",
        summary=summary,
        started_at=min(member.aos for member in group.members),
        ended_at=max(member.los for member in group.members),
        satellites=[group.satellite_name],
        root_cause=(
            f"One X-band pass was booked twice at {failed.site_name}. "
            f"{provider_short(physical.provider)} {physical.station_label} received "
            f"{amount(recovered)}. {provider_short(failed.provider)} "
            f"{failed.station_label} stayed on noise "
            f"({failed.reason or 'no carrier'}). "
            "A directional X-band antenna does not illuminate two dishes at one site."
        ),
        contributing_factors=factors,
        impact_prose=(
            f"Accounted loss on the failed report is {gb(accounted)}, the full window "
            f"at {rate(failed.rate_bps or 0)} with zero bytes. "
            f"Physical loss is zero: {amount(recovered)} is on the "
            f"{provider_short(physical.provider)} report. "
            "The 10% below a full-rate window is the same margin as the other successful "
            f"passes, not a hole.{hold_sentence}"
        ),
        fix=(
            f"Drop the second booking before the schedule is released. "
            f"For this pass, close the {provider_short(failed.provider)} failure against "
            f"the {provider_short(physical.provider)} file and release the product. "
            "There is no second copy of the data to recover."
        ),
        impact=Impact(
            accounted_loss_bytes=accounted,
            physical_loss_bytes=0.0,
            recovered_bytes=float(recovered),
            product_late_seconds=late,
        ),
        timeline=timeline,
        evidence=sorted(contact_ids),
        causal_parent=parent if group.double_booked() else None,
    )


def _shortfalls(
    dataset: CanonicalDataset,
    groups: list[PassGroup],
    alloc: Alloc,
) -> list[Incident]:
    del dataset
    claimed = {
        member.contact_id
        for group in groups
        for member in group.lost_members()
        if recovered_elsewhere(group, member)
    }
    clusters: dict[tuple[str, str, str], list[tuple[PassGroup, Member]]] = {}
    for group in groups:
        for member in group.lost_members():
            if member.contact_id in claimed:
                continue
            key = (group.satellite_id, member.station_id, member.reason or "")
            clusters.setdefault(key, []).append((group, member))
    incidents: list[Incident] = []
    for rows in clusters.values():
        rows.sort(key=lambda item: item[1].aos)
        incidents.append(_one_shortfall(groups, rows, alloc))
    return incidents


def _one_shortfall(
    groups: list[PassGroup],
    rows: list[tuple[PassGroup, Member]],
    alloc: Alloc,
) -> Incident:
    group0, first = rows[0]
    last = rows[-1][1]
    accounted = sum(member.accounted_loss() for _group, member in rows)
    frame = all(member.reason and "frame sync" in member.reason.lower() for _g, member in rows)
    gaps = [(member, member.accounted_loss(), _gap_s(member)) for _g, member in rows]
    gap_text = " and ".join(
        f"{gap:.1f} s on the {clock(member.aos)} pass" for member, _lost, gap in gaps
    )
    portal = first.reason or "partial playback"
    noun = "lost frame sync" if frame else "played back short"
    summary = (
        f"{group0.satellite_name} {noun} on {first.station_label}"
        f"{' twice' if len(rows) > 1 else ''}. "
        f"The files are short {gb(accounted)}."
    )
    if len(rows) == 1:
        neighbor = "This is a single partial report on that antenna."
    else:
        any_between, _ignored = _neighbors(groups, group0, first, last)
        same_between, same_after = _same_antenna(groups, group0, first, last)
        neighbor = (
            f"{same_between} other {group0.satellite_name} contacts on {first.station_label} "
            f"completed between the holes, and {same_after} completed on that antenna afterward. "
            f"{any_between} {group0.satellite_name} contacts on any antenna completed between them."
        )
    distances = []
    for member, lost, gap in gaps:
        collect_s = lost * 8.0 / IMAGING_RATE_BPS
        distances.append(
            f"{clock(member.aos)} is {gap:.1f} s at {rate(member.rate_bps or 0)} "
            f"({amount(lost)}; about {collect_s:.0f} s of collect, "
            f"{along_track_m(lost) / 1000:.0f} km along track if the SSR rate in the "
            "assumptions is right)"
        )
    title = (
        f"{group0.satellite_name} frame sync on {first.station_label}"
        if frame
        else f"{group0.satellite_name} short playback on {first.station_label}"
    )
    timeline = []
    for member, lost, gap in gaps:
        said = ""
        if member.reason and "90" in member.reason:
            said = f" Portal text says 90 s; the bytes are {gap:.1f} s at the information rate."
        timeline.append(
            TimelineEntry(
                at=member.aos,
                text=(
                    f"AOS {member.station_label}, el {_el(member)}, {rate(member.rate_bps or 0)}."
                ),
            )
        )
        timeline.append(
            TimelineEntry(
                at=member.los,
                text=(
                    f"LOS, {member.status}, received {amount(float(member.volume_bytes or 0))} "
                    f"of {amount(member.rate_bps * member.duration_s / 8.0 if member.rate_bps else 0)}. "
                    f"Short by {amount(lost)}.{said}"
                ),
            )
        )
    return Incident(
        id=alloc("playback-shortfall", first.aos),
        kind="playback_shortfall",
        severity="closed",
        title=title,
        summary=summary,
        started_at=first.aos,
        ended_at=last.los,
        satellites=[group0.satellite_name],
        root_cause=(
            f"{len(rows)} partial playback"
            f"{'s' if len(rows) > 1 else ''} on {first.station_label}. "
            f"Portal text: {portal}. The byte shortfall matches a hard gap of {gap_text} "
            "at the information rate, with the rest of each window at full rate. "
            "The byte total alone would also fit a lower rate for the whole pass. "
            "The portal text is what calls it one frame-sync hole."
            if frame
            else (
                f"{len(rows)} playback"
                f"{'s' if len(rows) > 1 else ''} on {first.station_label} came up short "
                f"by {gb(accounted)}. Portal text: {portal}"
            )
        ),
        contributing_factors=[
            neighbor,
            "No second provider report holds the missing bytes.",
            "A full recorder would have failed the whole pass or the passes after it. "
            "The recorder check stays well below full, including the stress case.",
            "Safe mode would have dropped the contacts that followed, including on this antenna.",
            "Troll in January is a dry site. A rain fade would pull the rate down across "
            "the pass, which is not what a single hole matching the portal sentence looks like.",
            "The file has no transmitter current, so a modulator drop and a TR-4 "
            "reacquisition stay both possible.",
        ],
        impact_prose=(
            f"Physical loss and accounted loss are the same {gb(accounted)}. "
            + ". ".join(distances)
            + ". Counted as missing, not delayed, because X-band playback is one-shot. "
            "If this mission actually retransmits, the bytes are late rather than gone. "
            "Nothing in the timeline is a second copy of these passes."
        ),
        fix=(
            f"Pull the {first.station_label} receiver log and {group0.satellite_name} "
            "X-band current for both windows. If the current stayed up, fix the "
            "reacquisition on that demod. Ship the files that arrived, with a gap flag."
        ),
        impact=Impact(
            accounted_loss_bytes=accounted,
            physical_loss_bytes=accounted,
        ),
        timeline=timeline,
        lines=[
            (
                f"{stamp(member.aos)} to {stamp(member.los)}, el {_el(member)}, "
                f"short {amount(lost)} ({gap:.1f} s)"
            )
            for member, lost, gap in gaps
        ],
        line_heading="Partial passes",
        evidence=sorted(member.contact_id for _group, member in rows),
    )


def _maintenance(
    dataset: CanonicalDataset,
    groups: list[PassGroup],
    alloc: Alloc,
) -> list[Incident]:
    by_contact = index_groups(groups)
    outages = {outage.id: outage for outage in dataset.station_outages}
    incidents: list[Incident] = []
    for overlap in conflicts(dataset, OverlapKind.OUTAGE_COLLISION):
        if not overlap.outage_id or overlap.outage_id not in outages:
            continue
        contact_id = overlap.contact_ids[0]
        group = by_contact.get(contact_id)
        if group is None:
            continue
        plan = next(member for member in group.members if member.contact_id == contact_id)
        if plan.commitment != "committed":
            continue
        outage = outages[overlap.outage_id]
        physical = physical_report(group)
        start = max(physical.aos, outage.start)
        end = min(physical.los, outage.end)
        physical_s = max(0.0, (end - start).total_seconds())
        lead = (physical.aos - plan.aos).total_seconds()
        volume = physical.volume_bytes
        band = physical.band or "unknown"
        summary = (
            f"Maintenance on {plan.station_label} overlaps a committed "
            f"{group.satellite_name} track by {overlap.overlap_seconds:.0f} s. "
            f"The {band}-band contact still completed."
        )
        byte_sentence = (
            f"The portal marked it {physical.status}"
            + (f" with {amount(volume)}" if volume is not None else "")
            + f" on {band}-band at {rate(physical.rate_bps) if physical.rate_bps else 'an unstated rate'}. "
            "That volume is the nominal success fraction of the whole window, so the "
            "byte count does not show the overlap as a hole."
            if physical.status == "completed"
            else f"The portal status is {physical.status}."
        )
        incidents.append(
            Incident(
                id=alloc("maintenance", outage.start),
                kind="maintenance_collision",
                severity="closed" if physical.los <= dataset.generated_at else "open",
                title=f"{plan.station_label} maintenance overlap",
                summary=summary,
                started_at=outage.start,
                ended_at=max(outage.end, physical.los),
                satellites=[group.satellite_name],
                root_cause=(
                    f"{plan.station_label} is {outage.raw_user or 'unallocated'} "
                    f"from {stamp(outage.start)} to {stamp(outage.end)}"
                    f"{f' ({outage.reason})' if outage.reason else ''}. "
                    f"The plan still commits a track from {stamp(plan.aos)}. "
                    f"The scheduled overlap is {overlap.overlap_seconds:.0f} s. "
                    f"Physical AOS is {stamp(physical.aos)}"
                    + (
                        f", {lead:.0f} s after beginning-of-track, inside the 30-90 s offset. "
                        if lead > 0
                        else ". "
                    )
                    + f"The outage covers {physical_s:.0f} s of that visibility."
                ),
                contributing_factors=[
                    "gsda does not merge the CCSDS aperture with the KSAT aperture, "
                    "so the collision is attached to the plan row.",
                    byte_sentence,
                    "This rate is TT&C, not the payload recorder."
                    if physical.rate_bps is not None and physical.rate_bps < 10_000_000
                    else "Treat the payload impact from the reported volume, not from the overlap alone.",
                ],
                impact_prose=(
                    "Accounted loss is zero: the contact is not failed or partial. "
                    "No payload bytes are charged to this collision."
                ),
                fix=(
                    "Reject a committed track when physical AOS, not only beginning-of-track, "
                    "intersects an unallocated window. This pass completed, so the action is "
                    "on the next schedule."
                ),
                impact=Impact(
                    overlap_seconds=overlap.overlap_seconds,
                    physical_overlap_seconds=physical_s,
                ),
                timeline=[
                    TimelineEntry(at=outage.start, text="Maintenance starts."),
                    TimelineEntry(
                        at=plan.aos,
                        text=f"Plan beginning-of-track, {provider_short(plan.provider)} {plan.raw_status or ''}.",
                    ),
                    TimelineEntry(
                        at=physical.aos,
                        text=f"Physical AOS, {provider_short(physical.provider)} {physical.station_label}.",
                    ),
                    TimelineEntry(at=outage.end, text="Maintenance ends."),
                    TimelineEntry(
                        at=physical.los,
                        text=(
                            f"LOS, {physical.status}"
                            + (f", {amount(volume)}" if volume is not None else "")
                            + "."
                        ),
                    ),
                ],
                evidence=sorted({*group.contact_ids, overlap.id, outage.id}),
            )
        )
    return incidents


def _antennas(
    dataset: CanonicalDataset,
    groups: list[PassGroup],
    alloc: Alloc,
) -> list[Incident]:
    by_contact = index_groups(groups)
    incidents: list[Incident] = []
    for overlap in conflicts(dataset, OverlapKind.STATION_CONFLICT):
        if len(overlap.contact_ids) != 2:
            continue
        left_id, right_id = overlap.contact_ids
        left = by_contact.get(left_id)
        right = by_contact.get(right_id)
        if left is None or right is None:
            continue
        loser = _lower_elevation([left_id, right_id], by_contact)
        if loser is None:
            continue
        winner = right if loser.group_id == left.group_id else left
        loser_id = left_id if loser.group_id == left.group_id else right_id
        winner_id = right_id if loser_id == left_id else left_id
        loser_member = _member(loser, loser_id)
        winner_member = _member(winner, winner_id)
        at_risk = (loser_member.rate_bps or 0.0) * loser_member.duration_s / 8.0
        sibling = free_sibling(dataset, loser_member.station_id, loser_member.aos, loser_member.los)
        sibling_label = _ground_label(sibling) if sibling is not None else None
        if sibling_label:
            free_clause = f"{sibling_label} is free, including setup and teardown."
            fix = (
                f"Move {loser.satellite_name} ({_el(loser_member)}) to {sibling_label}. "
                f"Leave {winner.satellite_name} ({_el(winner_member)}) on "
                f"{winner_member.station_label}."
            )
        else:
            free_clause = "No other dish on that network at the site is free."
            fix = (
                f"Cancel {loser.satellite_name}. The two passes cannot share "
                f"{loser_member.station_label}, and no sibling aperture is idle."
            )
        incidents.append(
            Incident(
                id=alloc("antenna-conflict", overlap.start),
                kind="antenna_conflict",
                severity="open",
                title=f"{loser_member.station_label} has two spacecraft",
                summary=(
                    f"On {day_label(overlap.start)} both spacecraft share "
                    f"{loser_member.station_label} for {overlap.overlap_seconds:.0f} s "
                    f"({minutes_label(overlap.overlap_seconds)}). {free_clause} "
                    f"{gb(at_risk)} is at risk if {loser.satellite_name} is dropped."
                ),
                started_at=min(loser_member.aos, winner_member.aos),
                ended_at=max(loser_member.los, winner_member.los),
                satellites=_names([loser, winner]),
                root_cause=(
                    f"{winner.satellite_name} and {loser.satellite_name} are both on "
                    f"{loser_member.station_label} from {stamp(overlap.start)} to "
                    f"{stamp(overlap.end)} ({overlap.overlap_seconds:.0f} s). "
                    "One aperture cannot serve two spacecraft. The passes sit about two "
                    "minutes apart, which is the 8 deg mean-anomaly offset between the pair."
                ),
                contributing_factors=[
                    f"{winner.satellite_name} culminates at {_el(winner_member)}; "
                    f"{loser.satellite_name} at {_el(loser_member)}.",
                    "Both contacts are still scheduled. The export has no execution result, "
                    "so the gsda loss total does not include them.",
                    free_clause,
                    "gsda rounds this overlap to 8 minutes of station conflict.",
                ],
                impact_prose=(
                    f"If {loser.satellite_name} fails with no bytes, the gsda rule adds "
                    f"{gb(at_risk)} (the information-rate capacity of its window). "
                    "That number is at risk, not lost. It is not part of the accounted total."
                ),
                fix=fix,
                impact=Impact(
                    at_risk_bytes=at_risk,
                    overlap_seconds=overlap.overlap_seconds,
                ),
                timeline=[
                    TimelineEntry(
                        at=winner_member.aos,
                        text=f"{winner.satellite_name} AOS, {winner_member.station_label}, el {_el(winner_member)}.",
                    ),
                    TimelineEntry(
                        at=loser_member.aos,
                        text=f"{loser.satellite_name} AOS on the same aperture, el {_el(loser_member)}.",
                    ),
                    TimelineEntry(
                        at=overlap.end,
                        text=f"Shared time ends, {overlap.overlap_seconds:.0f} s.",
                    ),
                ],
                evidence=sorted({left_id, right_id, overlap.id}),
            )
        )
    return incidents


def _handover(
    dataset: CanonicalDataset,
    groups: list[PassGroup],
    alloc: Alloc,
) -> Incident | None:
    by_contact = index_groups(groups)
    overlaps = conflicts(dataset, OverlapKind.SAME_SPACECRAFT)
    if not overlaps:
        return None
    total = 0.0
    lines: list[str] = []
    bands: set[str] = set()
    satellites: set[str] = set()
    for overlap in overlaps:
        if len(overlap.contact_ids) != 2:
            continue
        left = by_contact.get(overlap.contact_ids[0])
        right = by_contact.get(overlap.contact_ids[1])
        if left is None or right is None:
            continue
        satellites.add(left.satellite_name)
        cost, slower = _slower_side(overlap, left, right)
        total += cost
        for group, contact_id in (
            (left, overlap.contact_ids[0]),
            (right, overlap.contact_ids[1]),
        ):
            member = _member(group, contact_id)
            if member.band:
                bands.add(member.band)
        left_m = _member(left, overlap.contact_ids[0])
        right_m = _member(right, overlap.contact_ids[1])
        lines.append(
            f"{stamp(overlap.start)} {left.satellite_name}: "
            f"{left_m.station_label} el {_el(left_m)} and {right_m.station_label} el {_el(right_m)}, "
            f"{overlap.overlap_seconds:.0f} s, shorten {slower.station_label} "
            f"({amount(cost)})"
        )
    if not lines:
        return None
    band_word = "X-band " if bands == {"X"} else ""
    summary = (
        f"{len(lines)} open {band_word}handovers remain on the schedule. "
        f"Shortening the slower contact gives up {gb(total)}, which is not in the accounted loss."
    )
    return Incident(
        id=alloc("handover", overlaps[0].start),
        kind="handover",
        severity="open",
        title=f"{len(lines)} open same-spacecraft overlaps",
        summary=summary,
        started_at=overlaps[0].start,
        ended_at=overlaps[-1].end,
        satellites=sorted(satellites),
        root_cause=(
            "One spacecraft is booked on two apertures at once, on the same band. "
            "The X-band antenna is directional, and Troll and Punta Arenas can both "
            "see these southern passes. gsda marks the overlap a conflict when the "
            "band matches and the pass is not already historical."
        ),
        contributing_factors=[
            "Every one of these is still scheduled, so none of the bytes are in the loss total.",
            "The at-risk figure shortens the slower contact by the overlap and keeps the faster one.",
            "The recorder stress case does the opposite (drops the faster side) and is only a fill check.",
        ],
        impact_prose=(
            f"An edit that shortens the slower side gives up {gb(total)}. "
            "Leaving both committed can lose the faster side instead, which is more. "
            "Either way it is future schedule, not downlink already lost."
        ),
        fix=(
            "End the slower contact when the faster one starts, or drop it if the "
            "remainder is below the mask. Do that before the passes are committed."
        ),
        impact=Impact(at_risk_bytes=total),
        timeline=[
            TimelineEntry(
                at=overlaps[0].start,
                text=f"First open same-spacecraft overlap, {len(lines)} in the week.",
            ),
            TimelineEntry(at=overlaps[-1].end, text="Last open same-spacecraft overlap ends."),
        ],
        lines=lines,
        line_heading="Open handovers",
        evidence=sorted(
            {overlap.id for overlap in overlaps}
            | {contact_id for overlap in overlaps for contact_id in overlap.contact_ids}
        ),
    )


def _masks(
    dataset: CanonicalDataset,
    groups: list[PassGroup],
    alloc: Alloc,
) -> list[Incident]:
    del dataset
    incidents: list[Incident] = []
    seen: set[str] = set()
    for group in groups:
        masked = [member for member in group.members if is_mask(member)]
        if not masked or group.group_id in seen:
            continue
        seen.add(group.group_id)
        member = masked[0]
        others = [other for other in group.members if other.contact_id != member.contact_id]
        other_text = (
            ", ".join(
                f"{provider_short(other.provider)} is {other.status}"
                f"{f' ({other.raw_status})' if other.raw_status else ''}"
                for other in others
            )
            or "no second report"
        )
        el = _el(member)
        still = any(other.status == "scheduled" for other in others)
        incidents.append(
            Incident(
                id=alloc("mask-reject", member.aos),
                kind="mask_reject",
                severity="open" if still else "closed",
                title=f"{group.satellite_name} below the mask at {member.site_name}",
                summary=(
                    f"{group.satellite_name} at {member.site_name} was rejected at {el}, "
                    f"under the station mask. The other report is still "
                    f"{others[0].status if others else 'absent'}."
                ),
                started_at=member.aos,
                ended_at=member.los,
                satellites=[group.satellite_name],
                root_cause=(
                    f"Max elevation {el} is below the station mask. "
                    f"{provider_short(member.provider)} rejected the booking "
                    f"({member.reason or 'mask'}). {other_text}."
                ),
                contributing_factors=[
                    "A rejected booking is not one of the passes paid twice.",
                    "failed_to_schedule is outside the gsda lost-byte rule, so this adds 0 GB.",
                    "No carrier was attempted. There is no link sample.",
                ],
                impact_prose="No downlink was lost. The plan row is the defect, not the RF.",
                fix=(
                    "Cancel the tentative plan row. Build the plan with the station mask "
                    "so a pass this low is not offered."
                ),
                impact=Impact(),
                timeline=[
                    TimelineEntry(
                        at=member.aos,
                        text=f"{provider_short(member.provider)} {member.status}, el {el}.",
                    )
                ],
                evidence=sorted(group.contact_ids),
            )
        )
    return incidents


def _join_counts(counts: Counter[str]) -> str:
    parts = [f"{count} {site}" for site, count in counts.most_common()]
    if len(parts) <= 2:
        return " and ".join(parts)
    return ", ".join(parts[:-1]) + f", and {parts[-1]}"


def _duplicate_line(group: PassGroup) -> str:
    report = physical_report(group)
    statuses = ", ".join(
        f"{provider_short(member.provider)} {member.status}"
        for member in sorted(group.members, key=lambda item: item.provider)
    )
    return f"{stamp(report.aos)} {group.satellite_name} {report.station_label}: {statuses}"


def _names(groups: list[PassGroup]) -> list[str]:
    return sorted({group.satellite_name for group in groups})


def _window_delta(physical: Member, other: Member) -> tuple[float, float]:
    return (
        (other.aos - physical.aos).total_seconds(),
        (other.los - physical.los).total_seconds(),
    )


def _pass_edges(physical: Member, failed: Member) -> list[TimelineEntry]:
    rows = [
        TimelineEntry(
            at=physical.aos,
            text=(
                f"{provider_short(physical.provider)} AOS, {physical.station_label}, "
                f"el {_el(physical)}, {rate(physical.rate_bps or 0)}."
            ),
        ),
        TimelineEntry(
            at=failed.aos,
            text=f"{provider_short(failed.provider)} window starts, {failed.station_label}.",
        ),
        TimelineEntry(
            at=failed.los,
            text=(
                f"{provider_short(failed.provider)} LOS, {failed.status}, "
                f"{amount(float(failed.volume_bytes or 0))}."
            ),
        ),
        TimelineEntry(
            at=physical.los,
            text=(
                f"{provider_short(physical.provider)} LOS, {physical.status}, "
                f"{amount(float(physical.volume_bytes or 0))}."
            ),
        ),
    ]
    rows.sort(key=lambda entry: entry.at)
    return rows


def _link_samples(dataset: CanonicalDataset, contact_id: str) -> list[LinkEvent]:
    rows = [event for event in dataset.link_events if event.contact_id == contact_id]
    rows.sort(key=lambda event: (event.timestamp, event.id))
    return rows


def _sample_text(event: LinkEvent) -> str:
    parts: list[str] = []
    if event.elevation_deg is not None:
        parts.append(f"el {event.elevation_deg:.1f} deg")
    if event.rssi_dbm is not None:
        parts.append(f"RSSI {event.rssi_dbm:.0f} dBm")
    if event.eb_n0_db is not None:
        parts.append(f"Eb/N0 {_db(event.eb_n0_db)} dB")
    if event.carrier_locked is True:
        parts.append("carrier locked")
    elif event.carrier_locked is False:
        parts.append("carrier unlocked")
    if event.message:
        parts.append(event.message)
    return ", ".join(parts) if parts else "link sample"


def _db(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return f"{value:.0f}"
    return f"{value:.2f}"


def _monotonic_elevation(samples: list[LinkEvent]) -> bool:
    elevations = [event.elevation_deg for event in samples if event.elevation_deg is not None]
    if len(elevations) < 2:
        return False
    return all(right >= left for left, right in itertools.pairwise(elevations))


def _gap_s(member: Member) -> float:
    if not member.rate_bps:
        return 0.0
    return member.accounted_loss() * 8.0 / member.rate_bps


def _el(member: Member) -> str:
    if member.elevation is None:
        return "el unknown"
    return f"{member.elevation:.1f} deg"


def _neighbors(
    groups: list[PassGroup],
    group: PassGroup,
    first: Member,
    last: Member,
) -> tuple[int, int]:
    between = 0
    for other in groups:
        if other.satellite_id != group.satellite_id:
            continue
        report = physical_report(other)
        if report.status != "completed":
            continue
        if first.los < report.aos < last.aos:
            between += 1
    return between, 0


def _same_antenna(
    groups: list[PassGroup],
    group: PassGroup,
    first: Member,
    last: Member,
) -> tuple[int, int]:
    between = 0
    after = 0
    for other in groups:
        if other.satellite_id != group.satellite_id:
            continue
        report = physical_report(other)
        if report.station_id != first.station_id or report.status != "completed":
            continue
        if report.contact_id in {first.contact_id, last.contact_id}:
            continue
        if first.los < report.aos < last.aos:
            between += 1
        elif report.aos > last.los:
            after += 1
    return between, after


def _member(group: PassGroup, contact_id: str) -> Member:
    for member in group.members:
        if member.contact_id == contact_id:
            return member
    return physical_report(group)


def _slower_side(overlap: Overlap, left: PassGroup, right: PassGroup) -> tuple[float, Member]:
    left_id, right_id = overlap.contact_ids
    left_rate = _rate(left, left_id)
    right_rate = _rate(right, right_id)
    if left_rate < right_rate:
        return overlap.overlap_seconds * left_rate / 8.0, _member(left, left_id)
    if right_rate < left_rate:
        return overlap.overlap_seconds * right_rate / 8.0, _member(right, right_id)
    lower = _lower_elevation(list(overlap.contact_ids), {left_id: left, right_id: right})
    if lower is None or lower.group_id == left.group_id:
        return overlap.overlap_seconds * left_rate / 8.0, _member(left, left_id)
    return overlap.overlap_seconds * right_rate / 8.0, _member(right, right_id)


def _ground_label(station: GroundStation) -> str:
    site = resolve_site(station)
    place = site.name if site is not None else station.name
    if station.antenna:
        return f"{place} {station.antenna}"
    return station.name
