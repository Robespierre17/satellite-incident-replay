"""Self-contained HTML replay. The page loads nothing else."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from html import escape

from sire.formatutil import amount, gb, minutes_label, stamp_short
from sire.models import Check, Finding, Incident, RecorderSample, ReplayDocument

_KIND = {
    "duplicate_booking": "Duplicate booking",
    "status_disagreement": "Two outcomes",
    "playback_shortfall": "Short playback",
    "maintenance_collision": "Maintenance",
    "antenna_conflict": "Antenna conflict",
    "mask_reject": "Below mask",
    "handover": "Handover",
}

_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; background: #f4f1ea; color: #1c1915;
  font-family: "Segoe UI", Helvetica, sans-serif; line-height: 1.45; }
main { max-width: 40rem; margin: 0 auto; padding: 1rem 1rem 2.5rem; }
header h1 { font-size: 1.45rem; line-height: 1.2; margin: 0 0 0.3rem; font-weight: 650; }
.kicker { margin: 0; letter-spacing: 0.08em; text-transform: uppercase;
  font-size: 0.72rem; color: #8c2f2f; font-weight: 650; }
.dek { margin: 0.4rem 0 0; color: #3f3a33; }
.tiles { display: grid; grid-template-columns: 1fr 1fr; gap: 0.5rem; margin: 1rem 0; }
.tile { background: #fffdf8; border: 1px solid #e2dcd0; border-radius: 8px; padding: 0.65rem 0.75rem; }
.tile b { display: block; font-size: 1.35rem; font-weight: 700; }
.tile span { display: block; color: #5c564c; font-size: 0.82rem; }
h2 { font-size: 1.05rem; margin: 1.3rem 0 0.4rem; }
ol.findings { margin: 0; padding-left: 1.2rem; }
ol.findings li { margin: 0.35rem 0; }
ol.findings a { color: #1e4d7b; }
.gsda { margin: 0.6rem 0 0; }
.gsda summary { cursor: pointer; color: #5c564c; }
.gsda ul { margin: 0.4rem 0 0; padding-left: 1.1rem; }
figure { margin: 0.6rem 0 0; }
svg { width: 100%; height: auto; background: #fffdf8; border: 1px solid #e2dcd0; border-radius: 8px; }
.legend { display: flex; gap: 1rem; font-size: 0.82rem; color: #3f3a33; margin-top: 0.35rem; }
.swatch { display: inline-block; width: 0.8rem; height: 0.35rem; margin-right: 0.3rem; vertical-align: middle; }
figcaption, .note { color: #5c564c; font-size: 0.82rem; }
.days { list-style: none; margin: 0; padding: 0; }
.days li { display: grid; grid-template-columns: 6.2rem 1fr; gap: 0.4rem;
  padding: 0.35rem 0; border-top: 1px solid #e2dcd0; font-size: 0.9rem; }
article { background: #fffdf8; border: 1px solid #e2dcd0; border-left: 4px solid #8c2f2f;
  border-radius: 8px; padding: 0.8rem 0.9rem; margin: 0.7rem 0; }
article.closed { border-left-color: #1f6b3a; }
.badge { display: inline-block; font-size: 0.72rem; letter-spacing: 0.04em;
  text-transform: uppercase; font-weight: 650; }
.badge.open { color: #8a5a12; }
.badge.closed { color: #1f6b3a; }
article h3 { margin: 0.15rem 0 0.35rem; font-size: 1.05rem; }
article h4 { margin: 0.8rem 0 0.2rem; font-size: 0.78rem; letter-spacing: 0.06em;
  text-transform: uppercase; color: #5c564c; }
.tl { list-style: none; margin: 0; padding: 0; }
.tl li { display: grid; grid-template-columns: 7.6rem 1fr; gap: 0.4rem;
  padding: 0.28rem 0; border-top: 1px solid #efeae1; font-size: 0.88rem; }
.tl time { color: #5c564c; }
.check { border-left-color: #1f6b3a; }
.check.watch { border-left-color: #8a5a12; }
footer { color: #5c564c; font-size: 0.82rem; }
footer li { margin: 0.35rem 0; }
"""


def render_page(document: ReplayDocument) -> str:
    """Return one HTML document for a phone or a laptop."""
    title = f"{document.operator} incident replay"
    body = "\n".join(
        [
            _header(document, title),
            _tiles(document),
            _findings(document),
            _gsda(document),
            _chart(document),
            _days(document),
            _incidents(document),
            _checks(document),
            _footer(document),
        ]
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{_CSS}</style>
</head>
<body>
<main>
{body}
</main>
</body>
</html>
"""


def _header(document: ReplayDocument, title: str) -> str:
    when = _span(document)
    return (
        "<header>"
        '<p class="kicker">Helios Imaging</p>'
        f"<h1>{escape(title)}</h1>"
        f'<p class="dek">{escape(when)} What broke, and which of the headline losses are real.</p>'
        "</header>"
    )


def _span(document: ReplayDocument) -> str:
    if not document.days:
        return "No contacts."
    return f"{document.days[0].label} to {document.days[-1].label}, UTC."


def _tiles(document: ReplayDocument) -> str:
    numbers = document.headlines
    tiles = [
        (gb(numbers.accounted_loss_bytes), "accounted downlink loss"),
        (gb(numbers.physical_loss_bytes), "actually missing"),
        (str(numbers.double_booked_passes), "passes paid twice"),
        (str(numbers.maintenance_collisions), "maintenance collision"),
        (minutes_label(numbers.conflict_seconds), "antenna conflict"),
    ]
    cells = "".join(
        f'<div class="tile"><b>{escape(value)}</b><span>{escape(label)}</span></div>'
        for value, label in tiles
    )
    return f'<section class="tiles">{cells}</section>'


def _findings(document: ReplayDocument) -> str:
    items = "".join(_finding(item) for item in document.findings)
    return f'<h2>What broke</h2><ol class="findings">{items}</ol>'


def _finding(item: Finding) -> str:
    text = escape(item.text)
    if item.href:
        text = f'<a href="{escape(item.href, quote=True)}">{text}</a>'
    return f"<li>{text}</li>"


def _gsda(document: ReplayDocument) -> str:
    items = "".join(f"<li>{escape(line)}</li>" for line in document.gsda_lines)
    return (
        f'<details class="gsda"><summary>gsda summary, verbatim</summary><ul>{items}</ul></details>'
    )


def _chart(document: ReplayDocument) -> str:
    if not document.recorder:
        return ""
    svg, legend = _svg(document.recorder, document.recorder_capacity_bytes)
    caption = (
        f"Synthesized payload recorder, {gb(document.recorder_capacity_bytes)} capacity. "
        "Grey dashes are full. The amber dashes are 90% of capacity, the nominal playback. "
        "Day numbers are UTC. The trace assumes every scheduled playback happens."
    )
    return (
        "<h2>Recorder</h2>"
        f'<figure>{svg}<div class="legend">{legend}</div>'
        f"<figcaption>{escape(caption)}</figcaption></figure>"
    )


def _svg(samples: list[RecorderSample], capacity: float) -> tuple[str, str]:
    by_name: dict[str, list[RecorderSample]] = {}
    for sample in samples:
        by_name.setdefault(sample.name, []).append(sample)
    start = min(sample.at for sample in samples)
    end = max(sample.at for sample in samples)
    span = max((end - start).total_seconds(), 1.0)
    width, height = 360.0, 128.0
    left, right, top, bottom = 52.0, 6.0, 8.0, 18.0
    plot_w = width - left - right
    plot_h = height - top - bottom

    def y_of(fraction: float) -> float:
        return top + (1.0 - fraction) * plot_h

    def x_of(moment: datetime) -> float:
        return left + (moment - start).total_seconds() / span * plot_w

    colors = ["#1e4d7b", "#a15c07", "#1f6b3a"]
    parts: list[str] = [
        f'<line x1="{left:.1f}" y1="{y_of(1):.1f}" x2="{width - right:.1f}" y2="{y_of(1):.1f}" stroke="#c4bdb2" stroke-dasharray="3 3"/>',
        f'<line x1="{left:.1f}" y1="{y_of(0.9):.1f}" x2="{width - right:.1f}" y2="{y_of(0.9):.1f}" stroke="#8a5a12" stroke-dasharray="2 3"/>',
    ]
    legend: list[str] = []
    for index, (name, rows) in enumerate(sorted(by_name.items())):
        points: list[str] = []
        for row in rows:
            points.append(f"{x_of(row.at):.2f},{y_of(row.fill_bytes / capacity):.2f}")
        color = colors[index % len(colors)]
        parts.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="1.6" points="{" ".join(points)}"/>'
        )
        legend.append(
            f'<span><i class="swatch" style="background:{color}"></i>{escape(name)}</span>'
        )
    for fraction, label in (
        (1.0, f"{capacity / 1e9:.0f} GB"),
        (0.9, "90%"),
        (0.0, "0"),
    ):
        parts.append(
            f'<text x="{left - 4:.1f}" y="{y_of(fraction) + 3:.1f}" text-anchor="end" '
            f'font-size="8" fill="#5c564c">{escape(label)}</text>'
        )
    cursor = start.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    if cursor < start:
        cursor += timedelta(days=1)
    while cursor <= end:
        parts.append(
            f'<text x="{x_of(cursor):.1f}" y="{height - 4:.1f}" text-anchor="middle" '
            f'font-size="8" fill="#5c564c">{cursor:%d}</text>'
        )
        cursor += timedelta(days=1)
    svg = (
        f'<svg viewBox="0 0 {width:.0f} {height:.0f}" role="img" aria-label="Recorder fill">'
        f"{''.join(parts)}</svg>"
    )
    return svg, "".join(legend)


def _days(document: ReplayDocument) -> str:
    if not document.days:
        return ""
    rows = []
    for day in document.days:
        bits = [f"{day.physical_passes} passes"]
        if day.failed_reports:
            rows_word = "report" if day.failed_reports == 1 else "reports"
            bits.append(f"{day.failed_reports} failed {rows_word}")
        if day.partial_reports:
            rows_word = "report" if day.partial_reports == 1 else "reports"
            bits.append(f"{day.partial_reports} partial {rows_word}")
        if day.payload_received_bytes:
            bits.append(f"{amount(day.payload_received_bytes)} down")
        if day.conflict_seconds:
            bits.append(f"{minutes_label(day.conflict_seconds)} station conflict")
        rows.append(f"<li><b>{escape(day.label)}</b><span>{escape(', '.join(bits))}</span></li>")
    return f'<h2>Week</h2><ul class="days">{"".join(rows)}</ul>'


def _incidents(document: ReplayDocument) -> str:
    if not document.incidents:
        return "<h2>Incidents</h2><p>No incidents in this timeline.</p>"
    cards = "".join(_incident(incident) for incident in document.incidents)
    return f"<h2>Incident reports</h2>{cards}"


def _incident(incident: Incident) -> str:
    state = "open" if incident.severity == "open" else "closed"
    factors = "".join(f"<li>{escape(item)}</li>" for item in incident.contributing_factors)
    timeline = "".join(
        f"<li><time>{escape(stamp_short(entry.at))}</time><span>{escape(entry.text)}</span></li>"
        for entry in incident.timeline
    )
    extra = _detail_list(incident.line_heading, incident.lines)
    extra += _detail_list(incident.secondary_heading, incident.secondary_lines)
    return (
        f'<article id="{escape(incident.id, quote=True)}" class="{state}">'
        f'<p class="badge {state}">{escape(state)} · {escape(_KIND.get(incident.kind, incident.kind))}</p>'
        f"<h3>{escape(incident.title)}</h3>"
        f"<p>{escape(incident.summary)}</p>"
        f'<h4>Timeline</h4><ol class="tl">{timeline}</ol>'
        f"<h4>Root cause</h4><p>{escape(incident.root_cause)}</p>"
        f"<h4>Contributing factors</h4><ul>{factors}</ul>"
        f"<h4>Impact</h4><p>{escape(incident.impact_prose)}</p>"
        f"<h4>Fix</h4><p>{escape(incident.fix)}</p>"
        f"{extra}</article>"
    )


def _detail_list(heading: str | None, lines: list[str]) -> str:
    if not lines:
        return ""
    label = heading or "Details"
    items = "".join(f"<li>{escape(line)}</li>" for line in lines)
    return f"<details><summary>{escape(label)}</summary><ul>{items}</ul></details>"


def _checks(document: ReplayDocument) -> str:
    cards = "".join(_check(item) for item in document.checks)
    return f"<h2>Checked</h2>{cards}"


def _check(item: Check) -> str:
    state = "watch" if item.status == "watch" else "clear"
    return (
        f'<article id="check-{escape(item.id, quote=True)}" class="check {state}">'
        f'<p class="badge {state}">{escape(item.status)}</p>'
        f"<h3>{escape(item.title)}</h3>"
        f"<p>{escape(item.detail)}</p></article>"
    )


def _footer(document: ReplayDocument) -> str:
    bullets = "".join(f"<li>{escape(line)}</li>" for line in document.assumptions)
    note = (
        f"Synthetic Helios Imaging week. gsda {document.gsda_version}, "
        f"commit {document.gsda_commit}. Not for pointing or operations."
    )
    return f"<footer><h2>Assumptions</h2><ul>{bullets}</ul><p>{escape(note)}</p></footer>"
