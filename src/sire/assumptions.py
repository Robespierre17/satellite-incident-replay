"""Constants for the Helios week replay.

The orbit numbers come from the fictional TLE in the gsda generator. The
recorder numbers are a model, not telemetry. See ``assumption_lines``.
"""

from __future__ import annotations

import math

# gsda commit that produced the vendored timeline and the Oslo CSV row.
GSDA_COMMIT = "21fe9a205c26ae861f5b4f455a2b3f4900d2a088"
GSDA_REPO = "https://github.com/Robespierre17/ground-system-data-adapter"

# Mean motion printed in scripts/generate_helios_week.py (15.05000000 rev/day).
MEAN_MOTION_REV_PER_DAY = 15.05
# HELIOS-2's mean anomaly is 8 degrees ahead of HELIOS-1 in that generator.
PHASE_DEG_BY_NAME = {"HELIOS-1": 0.0, "HELIOS-2": 8.0}
MU_M3_S2 = 3.986004418e14
EARTH_RADIUS_M = 6_371_000.0

# Decimal SI, matching gsda's GB (10^9 bytes, not GiB).
SSR_CAPACITY_BYTES = 384_000_000_000
IMAGING_RATE_BPS = 400_000_000
COLLECT_SECONDS = 360.0
INITIAL_FILL_FRACTION = 0.45
# Successful fixture passes land near 90% of information-rate capacity.
# Physical loss is the shortfall below this fraction, not below a full-rate window.
NOMINAL_PLAYBACK_FRACTION = 0.90
# S-band TT&C in this timeline is 1.5 Mbit/s. Payload X-band is 150 or 320.
PAYLOAD_RATE_FLOOR_BPS = 10_000_000

# The operator's own CCSDS plan. Matching it to a portal booking is not a second invoice.
PLAN_PROVIDER = "ccsds-simple-schedule"
# A commercial pair shorter than this, or below this elevation, is not a booking we count as paid.
MIN_BOOKING_DURATION_S = 120.0
MIN_BOOKING_ELEVATION_DEG = 10.0
# Practical coded X-band (DVB-S2 / CCSDS) does not close below this Eb/N0.
MIN_LOCKED_EB_N0_DB = 4.0

# Helios is modeled as one-shot X-band playback. Most EO missions retransmit from
# the recorder; set this false and the shortfall is late, not missing.
ONE_SHOT_PLAYBACK = True

# Used only to decide whether another dish can take a moved pass.
SETUP_SECONDS = 180.0
TEARDOWN_SECONDS = 120.0

# Hold a product while a duplicate_status_disagreement is still in the file.
PRODUCT_SLA_SECONDS = 4 * 3600.0

# Recorder check goes to "watch" if the projection touches the top of the SSR.
RECORDER_WATCH_RATIO = 0.98
# A gap longer than this between executed contacts is worth a sentence.
SAFE_MODE_GAP_ORBITS = 3.0


def period_seconds() -> float:
    """Orbital period from the generator mean motion."""
    return 86400.0 / MEAN_MOTION_REV_PER_DAY


def semi_major_m() -> float:
    """Circular semi-major axis for that mean motion."""
    mean_motion = 2.0 * math.pi / period_seconds()
    return float((MU_M3_S2 / mean_motion**2) ** (1.0 / 3.0))


def altitude_m() -> float:
    """Altitude above a spherical Earth of radius ``EARTH_RADIUS_M``."""
    return semi_major_m() - EARTH_RADIUS_M


def ground_track_m_s() -> float:
    """Ground-track speed, inertial velocity scaled by Earth radius over semi-major axis."""
    axis = semi_major_m()
    inertial = math.sqrt(MU_M3_S2 / axis)
    return inertial * EARTH_RADIUS_M / axis


def along_track_m(nbytes: float) -> float:
    """Along-track distance if ``nbytes`` were recorded at ``IMAGING_RATE_BPS``."""
    return nbytes * 8.0 / IMAGING_RATE_BPS * ground_track_m_s()


def collect_seconds_for_bytes(nbytes: float) -> float:
    """Seconds of imaging at ``IMAGING_RATE_BPS`` that produce ``nbytes``."""
    return nbytes * 8.0 / IMAGING_RATE_BPS


def _playback_assumption() -> str:
    """One sentence that follows ONE_SHOT_PLAYBACK."""
    if ONE_SHOT_PLAYBACK:
        mode = (
            "X-band playback is one-shot. A hole is missing unless another provider "
            "report of the same pass holds the bytes."
        )
    else:
        mode = "X-band playback is replayed from the recorder, so a hole is late rather than gone."
    return (
        f"{mode} ONE_SHOT_PLAYBACK selects which of those applies. Most Earth-observation "
        "missions retransmit. gsda's accounted loss stays full-rate capacity minus received "
        "bytes on each failed or partial report. Actually missing, when playback is one-shot, "
        f"is only the shortfall below {NOMINAL_PLAYBACK_FRACTION:.0%} of that capacity. "
        "The rest of the gap down from full rate is the same margin as a successful pass."
    )


def assumption_lines() -> list[str]:
    """Sentences printed by ``sire assumptions`` and embedded in the HTML page."""
    period_min = period_seconds() / 60.0
    offset_min = 8.0 / 360.0 * period_min
    altitude_km = altitude_m() / 1000.0
    speed = ground_track_m_s() / 1000.0
    return [
        (
            "Times are UTC. The timeline is gsda schema 1.1.0 from commit "
            f"{GSDA_COMMIT}. KSAT planned times are AOS/LOS. The CCSDS plan is "
            "beginning-of-track, 30-90 s earlier. An AWS reservation is inset by "
            "about 20 s after AOS and 15 s before LOS, unless that would invert the window."
        ),
        (
            "A possible_duplicate is two providers, one site, and at least 80% of the "
            "shorter window in common. Reports that share a pass_group_id are one "
            "physical pass. Station records are not merged across networks."
        ),
        (
            f"Orbit: mean motion {MEAN_MOTION_REV_PER_DAY} rev/day from the fictional TLE, "
            f"period {period_min:.2f} min, about {altitude_km:.0f} km above a "
            f"{EARTH_RADIUS_M / 1000:.0f} km Earth. Ground-track speed used for distances "
            f"is {speed:.2f} km/s. HELIOS-2's mean anomaly is 8 deg ahead of HELIOS-1, "
            f"about {offset_min:.2f} min. Collect phase is measured from 00:00Z on the "
            "first day of the timeline. The absolute anomaly was chosen by gsda so that "
            "HELIOS-1 is over Svalbard during the maintenance window; collects are not "
            "tied to a real latitude."
        ),
        (
            f"Payload recorder: {SSR_CAPACITY_BYTES / 1e9:.0f} GB decimal, dual-port. "
            f"One {COLLECT_SECONDS:.0f} s collect per orbit is written at "
            f"{IMAGING_RATE_BPS / 1e6:.0f} Mbit/s. Initial fill is "
            f"{INITIAL_FILL_FRACTION:.0%}. These three numbers are not telemetered. "
            "They are a round model that can supply the X-band volumes in the fixture "
            "without going empty or full. A completed or partial pass removes the "
            f"reported bytes. A future pass removes {NOMINAL_PLAYBACK_FRACTION:.0%} of "
            "information-rate capacity, the fraction the fixture uses for a success. "
            "S-band at 1.5 Mbit/s is TT&C and does not touch the recorder."
        ),
        _playback_assumption(),
        (
            "The X-band payload antenna is modeled as a steered beam, not isoflux. "
            f"At about {altitude_km:.0f} km a narrow beam still covers tens of km on the "
            "ground, so two dishes at one site both see the carrier. Two sites thousands "
            "of km apart are not in one beam. An isoflux antenna would make same-spacecraft "
            "handovers non-events. The handover byte figure is an upper bound under the "
            "steered-beam model: those overlaps are short and one side is often near the mask, "
            "which is acquisition time rather than payload data."
        ),
        (
            "Paid twice means two commercial networks on one pass that lasts at least "
            f"{MIN_BOOKING_DURATION_S:.0f} s and reaches at least "
            f"{MIN_BOOKING_ELEVATION_DEG:.0f} deg. "
            "The operator CCSDS plan matched to one portal booking is the same reservation, "
            "not a second invoice. Svalbard in this timeline has one network."
        ),
        (
            "A product stays held while duplicate_status_disagreement is still in the "
            f"file. Lateness is measured from LOS plus a {PRODUCT_SLA_SECONDS / 3600:.0f} h "
            "SLA to the schedule export time. The file does not record an earlier release."
        ),
        (
            f"Moving a pass needs {SETUP_SECONDS / 60:.0f} min of setup and "
            f"{TEARDOWN_SECONDS / 60:.0f} min of teardown on the other dish. "
            "The handover number is the slower side of each open same-spacecraft "
            "X-band overlap. The recorder stress case drops the faster side, and the "
            "whole lower-elevation pass of an open antenna conflict."
        ),
        (
            "No battery, thermal, or transmitter-current samples are invented. Link "
            "samples are only those in the gsda file. A carrier_locked flag is not "
            "turned into a lock transition. The Europe/Oslo row is transcribed from "
            "the KSAT fixture. A DST fault is an ambiguous or nonexistent wall time; "
            "this week is neither (Europe/Oslo springs forward on 28 Mar 2027)."
        ),
    ]
