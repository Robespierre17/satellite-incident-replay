"""Display helpers shared by the report text and the HTML page."""

from __future__ import annotations

from datetime import UTC, datetime


def gb(nbytes: float) -> str:
    """Decimal gigabytes, matching the gsda headline (10^9 bytes)."""
    value = nbytes / 1_000_000_000
    if abs(value - round(value)) < 1e-6:
        return f"{value:.0f} GB"
    return f"{value:.2f} GB"


def amount(nbytes: float) -> str:
    """GB when the value is at least 1 GB, otherwise MB."""
    if abs(nbytes) >= 1_000_000_000:
        return gb(nbytes)
    return f"{nbytes / 1_000_000:.1f} MB"


def rate(bps: float) -> str:
    """Information rate, decimal Mbit/s or kbit/s."""
    mbit = bps / 1_000_000
    if mbit >= 10:
        return f"{mbit:.0f} Mbit/s"
    if mbit >= 1:
        return f"{mbit:.1f} Mbit/s"
    return f"{bps / 1e3:.0f} kbit/s"


def stamp(moment: datetime) -> str:
    """UTC timestamp to the second."""
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%SZ")


def clock(moment: datetime) -> str:
    """UTC time of day."""
    return moment.astimezone(UTC).strftime("%H:%M:%SZ")


def stamp_short(moment: datetime) -> str:
    """Day and time, short enough for a phone timeline."""
    return moment.astimezone(UTC).strftime("%d %b %H:%MZ")


def day_key(moment: datetime) -> str:
    """ISO date in UTC."""
    return moment.astimezone(UTC).strftime("%Y-%m-%d")


def day_label(moment: datetime) -> str:
    """Short day label, for example Mon 18 Jan."""
    return moment.astimezone(UTC).strftime("%a %d %b")


def human_delay(seconds: float) -> str:
    """Hours and minutes, rounded to the nearest minute."""
    minutes = round(seconds / 60.0)
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{sign}{hours} h {mins} min"
    if hours:
        return f"{sign}{hours} h"
    return f"{sign}{mins} min"


def minutes_label(seconds: float) -> str:
    """Minute label. Near-integer values use the same rounding as gsda's ``:.0f``."""
    minutes = seconds / 60.0
    rounded = float(f"{minutes:.0f}")
    if abs(minutes - rounded) < 0.05:
        return f"{rounded:.0f} min"
    return f"{minutes:.1f} min"


def provider_short(provider: str) -> str:
    """Short network name for a report line."""
    return {
        "aws-ground-station": "AWS",
        "ccsds-simple-schedule": "CCSDS",
        "ksat": "KSAT",
    }.get(provider, provider)
