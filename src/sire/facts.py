"""Pass groups and the gsda loss rule, read off a canonical timeline."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from gsda.codes import Code
from gsda.models import (
    CanonicalDataset,
    Commitment,
    Contact,
    ContactStatus,
    Overlap,
    OverlapDisposition,
    OverlapKind,
)
from gsda.sites import resolve_site

from sire.assumptions import (
    MIN_BOOKING_DURATION_S,
    MIN_BOOKING_ELEVATION_DEG,
    NOMINAL_PLAYBACK_FRACTION,
    PAYLOAD_RATE_FLOOR_BPS,
    PLAN_PROVIDER,
)

_NOT_BOOKED = frozenset({ContactStatus.CANCELLED.value, ContactStatus.FAILED_TO_SCHEDULE.value})
_EXECUTED = frozenset(
    {
        ContactStatus.COMPLETED.value,
        ContactStatus.PARTIAL.value,
        ContactStatus.FAILED.value,
    }
)
_LOST = frozenset({ContactStatus.FAILED.value, ContactStatus.PARTIAL.value})
_WINDOW_RANK = {"scheduled_aos": 0, "reservation": 1, "beginning_of_track": 2}


def accounted_loss_contact(contact: Contact) -> float:
    """gsda's per-contact loss: capacity of the planned window minus received bytes."""
    if contact.status not in (ContactStatus.FAILED, ContactStatus.PARTIAL):
        return 0.0
    if contact.downlink_rate_bps is None:
        return 0.0
    duration = (contact.planned_los - contact.planned_aos).total_seconds()
    capacity = contact.downlink_rate_bps * duration / 8.0
    received = float(contact.data_volume_bytes or 0)
    return max(0.0, capacity - received)


def total_accounted_loss(dataset: CanonicalDataset) -> float:
    """Sum of :func:`accounted_loss_contact`. This is the 25.33 GB figure."""
    return sum(accounted_loss_contact(contact) for contact in dataset.contacts)


def station_conflict_seconds(dataset: CanonicalDataset) -> float:
    """Seconds of open station conflicts, the quantity gsda rounds to minutes."""
    return sum(
        overlap.overlap_seconds
        for overlap in dataset.overlaps
        if overlap.kind is OverlapKind.STATION_CONFLICT
        and overlap.disposition is OverlapDisposition.CONFLICT
    )


def maintenance_collision_count(dataset: CanonicalDataset) -> int:
    """Committed passes that intersect a station outage. Same rule as gsda."""
    by_id = {contact.id: contact for contact in dataset.contacts}
    hits: set[str] = set()
    for overlap in dataset.overlaps:
        if overlap.kind is not OverlapKind.OUTAGE_COLLISION or not overlap.contact_ids:
            continue
        contact = by_id.get(overlap.contact_ids[0])
        if contact is not None and contact.commitment is Commitment.COMMITTED:
            hits.add(contact.id)
    return len(hits)


def timeline_span(dataset: CanonicalDataset) -> tuple[datetime, datetime] | None:
    """UTC midnight span covering contacts and outages. The end is exclusive."""
    instants: list[datetime] = []
    for contact in dataset.contacts:
        instants.extend((contact.planned_aos, contact.planned_los))
    for outage in dataset.station_outages:
        instants.extend((outage.start, outage.end))
    if not instants:
        return None
    first = min(instants).astimezone(UTC)
    last = max(instants).astimezone(UTC)
    start = first.replace(hour=0, minute=0, second=0, microsecond=0)
    stop = last.replace(hour=0, minute=0, second=0, microsecond=0)
    if stop < last:
        stop += timedelta(days=1)
    if stop <= start:
        stop = start + timedelta(days=1)
    return start, stop


class Member:
    """One provider report inside a pass group."""

    def __init__(self, contact: Contact, dataset: CanonicalDataset) -> None:
        station = next(
            (item for item in dataset.ground_stations if item.id == contact.ground_station_id),
            None,
        )
        site = resolve_site(station) if station is not None else None
        place = site.name if site is not None else (station.name if station is not None else "")
        if station is not None and station.antenna:
            label = f"{place} {station.antenna}"
        elif station is not None and station.site_code:
            label = f"{place} ({station.site_code})"
        elif station is not None:
            label = station.name
        else:
            label = contact.ground_station_id
        self.contact_id = contact.id
        self.provider = contact.provider
        self.status = contact.status.value
        self.raw_status = contact.raw_status
        self.commitment = contact.commitment.value
        self.window_kind = contact.window_kind.value
        self.aos = contact.planned_aos
        self.los = contact.planned_los
        self.station_id = contact.ground_station_id
        self.station_label = label
        self.site_name = place or label
        self.band = contact.band.value if contact.band is not None else None
        self.rate_bps = contact.downlink_rate_bps
        self.elevation = contact.max_elevation_deg
        self.volume_bytes = contact.data_volume_bytes
        self.reason = contact.failure_reason
        self.category = contact.failure_category.value if contact.failure_category else None

    @property
    def duration_s(self) -> float:
        return (self.los - self.aos).total_seconds()

    @property
    def payload(self) -> bool:
        return self.rate_bps is not None and self.rate_bps >= PAYLOAD_RATE_FLOOR_BPS

    def capacity_bytes(self) -> float:
        if self.rate_bps is None:
            return 0.0
        return self.rate_bps * self.duration_s / 8.0

    def accounted_loss(self) -> float:
        """gsda's rule: full information-rate capacity minus received bytes."""
        if self.status not in _LOST or self.rate_bps is None:
            return 0.0
        received = float(self.volume_bytes or 0)
        return max(0.0, self.capacity_bytes() - received)

    def physical_loss(self) -> float:
        """Shortfall below the nominal playback fraction.

        Successful passes in this fixture land near that fraction. The margin
        down from a full-rate window is not a hole.
        """
        if self.status not in _LOST or self.rate_bps is None:
            return 0.0
        nominal = NOMINAL_PLAYBACK_FRACTION * self.capacity_bytes()
        received = float(self.volume_bytes or 0)
        return max(0.0, nominal - received)

    def hole_seconds(self) -> float:
        """Seconds at the information rate equal to :meth:`physical_loss`."""
        if not self.rate_bps:
            return 0.0
        return self.physical_loss() * 8.0 / self.rate_bps

    def below_booking_minimum(self) -> bool:
        """Too short, or too low, to count as a pass that was paid for."""
        if self.duration_s < MIN_BOOKING_DURATION_S:
            return True
        return self.elevation is not None and self.elevation < MIN_BOOKING_ELEVATION_DEG


class PassGroup:
    """One physical pass: every provider report that shares a pass_group_id."""

    def __init__(
        self,
        group_id: str,
        satellite_id: str,
        satellite_name: str,
        members: list[Member],
    ) -> None:
        self.group_id = group_id
        self.satellite_id = satellite_id
        self.satellite_name = satellite_name
        self.members = tuple(sorted(members, key=lambda item: item.contact_id))

    @property
    def contact_ids(self) -> tuple[str, ...]:
        return tuple(member.contact_id for member in self.members)

    def playback(self) -> Member | None:
        """The report whose window is closest to physical AOS, among payload rates."""
        payload = [member for member in self.members if member.payload]
        if not payload:
            return None
        return min(
            payload,
            key=lambda member: (
                _WINDOW_RANK.get(member.window_kind, 9),
                member.aos,
                member.contact_id,
            ),
        )

    def received_bytes(self) -> int | None:
        """Largest volume on a completed or partial report. A failed zero does not win."""
        volumes = [
            member.volume_bytes
            for member in self.members
            if member.status in {ContactStatus.COMPLETED.value, ContactStatus.PARTIAL.value}
            and member.volume_bytes is not None
        ]
        if not volumes:
            return None
        return max(volumes)

    def executed(self) -> bool:
        return any(member.status in _EXECUTED for member in self.members)

    def booked_members(self) -> list[Member]:
        return [member for member in self.members if member.status not in _NOT_BOOKED]

    def commercial_booked(self) -> list[Member]:
        """Bookings on a network that invoices, not the operator's own plan."""
        return [member for member in self.booked_members() if member.provider != PLAN_PROVIDER]

    def below_booking_minimum(self) -> bool:
        return physical_report(self).below_booking_minimum()

    def commercial_pair(self) -> bool:
        return len({member.provider for member in self.commercial_booked()}) >= 2

    def double_booked(self) -> bool:
        """Paid twice: two commercial providers, and the pass meets the booking minimum."""
        return self.commercial_pair() and not self.below_booking_minimum()

    def plan_matched(self) -> bool:
        """Operator plan plus one commercial booking of the same pass. Not a second invoice."""
        providers = {member.provider for member in self.booked_members()}
        if PLAN_PROVIDER not in providers:
            return False
        return len(providers - {PLAN_PROVIDER}) == 1

    def lost_members(self) -> tuple[Member, ...]:
        return tuple(member for member in self.members if member.status in _LOST)

    def booked_site(self) -> str:
        booked = [member for member in self.members if member.status not in _NOT_BOOKED]
        chosen = booked or list(self.members)
        playback = self.playback()
        if playback is not None and playback in chosen:
            return playback.site_name
        return chosen[0].site_name


def physical_report(group: PassGroup) -> Member:
    """The report closest to a measured AOS, payload or not.

    ``scheduled_aos`` beats a reservation, which beats beginning-of-track.
    """
    return min(
        group.members,
        key=lambda member: (
            _WINDOW_RANK.get(member.window_kind, 9),
            member.aos,
            member.contact_id,
        ),
    )


def recovered_elsewhere(group: PassGroup, member: Member) -> bool:
    """True when another report of this pass actually received bytes."""
    return any(
        other.contact_id != member.contact_id
        and other.status in {ContactStatus.COMPLETED.value, ContactStatus.PARTIAL.value}
        and (other.volume_bytes or 0) > 0
        for other in group.members
    )


def is_mask(member: Member) -> bool:
    if member.category == "mask":
        return True
    return bool(member.reason and "mask" in member.reason.lower())


def build_groups(dataset: CanonicalDataset) -> list[PassGroup]:
    """Group contacts the way merge did, one physical pass per pass_group_id."""
    names = {satellite.id: satellite.name for satellite in dataset.satellites}
    buckets: dict[str, list[Member]] = {}
    owners: dict[str, str] = {}
    for contact in dataset.contacts:
        group_id = contact.pass_group_id or contact.id
        buckets.setdefault(group_id, []).append(Member(contact, dataset))
        owners[group_id] = contact.satellite_id
    groups: list[PassGroup] = []
    for group_id, members in buckets.items():
        satellite_id = owners[group_id]
        groups.append(
            PassGroup(
                group_id,
                satellite_id,
                names.get(satellite_id, satellite_id),
                members,
            )
        )
    groups.sort(key=lambda group: (_group_aos(group), group.group_id))
    return groups


def _group_aos(group: PassGroup) -> datetime:
    playback = group.playback()
    if playback is not None:
        return playback.aos
    return min(member.aos for member in group.members)


def index_groups(groups: list[PassGroup]) -> dict[str, PassGroup]:
    """Map every contact id to its physical pass."""
    return {contact_id: group for group in groups for contact_id in group.contact_ids}


def conflicts(dataset: CanonicalDataset, kind: OverlapKind) -> list[Overlap]:
    """Open overlaps of one kind, earliest first."""
    found = [
        overlap
        for overlap in dataset.overlaps
        if overlap.kind is kind and overlap.disposition is OverlapDisposition.CONFLICT
    ]
    found.sort(key=lambda overlap: (overlap.start, overlap.id))
    return found


def issue_mentions(dataset: CanonicalDataset, code: str, contact_ids: set[str]) -> bool:
    """True when an issue of ``code`` points at one of ``contact_ids``."""
    for issue in dataset.issues:
        if issue.code != code:
            continue
        if issue.record_id in contact_ids:
            return True
        if any(contact_id in issue.message for contact_id in contact_ids):
            return True
    return False


def disagreement_still_open(dataset: CanonicalDataset, contact_ids: set[str]) -> bool:
    return issue_mentions(dataset, Code.DUPLICATE_STATUS_DISAGREEMENT, contact_ids)
