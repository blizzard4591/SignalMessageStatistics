# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the statistics as one self-contained HTML file.

The report contains contact names and numbers only, never message text.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from html import escape
from pathlib import Path

from .colors import OTHER_COLOR, assign_contact_colors
from .formatting import format_amount, percent
from .line_chart import build_cumulative_line_chart
from .stats import METRICS, ContactStats, Totals, ranked
from .timing import Timings

STYLESHEET_PATH = Path(__file__).with_name("report.css")
HOLE_COLOR = "#fffaf4"  # the donut hole and the box behind the total in it


@dataclass(frozen=True)
class ReportOptions:
    mode: str = "count"
    days: int = 14
    top_n: int = 12
    include_all: bool = False
    log_scale: bool = False


def build_html_report(
    stats: list[ContactStats], options: ReportOptions, timings: Timings | None = None
) -> str:
    if timings is None:
        timings = Timings()
    metric = METRICS[options.mode]
    unit = metric.unit
    unit_title = unit[:1].upper() + unit[1:]
    days = options.days
    top_n = options.top_n
    lifetime_stats = ranked(stats)
    window_stats = ranked(stats, window=True)
    colors = assign_contact_colors(
        [stat.recipient_id for stat in lifetime_stats[:top_n]],
        [stat.recipient_id for stat in window_stats[:top_n]],
    )
    lifetime = _sum_totals(lifetime_stats, window=False)
    window = _sum_totals(lifetime_stats, window=True)

    first_seen = [stat.first_seen for stat in stats if stat.first_seen]
    last_seen = [stat.last_seen for stat in stats if stat.last_seen]
    earliest = f"{min(first_seen):%Y-%m-%d %H:%M}" if first_seen else "n/a"
    latest = f"{max(last_seen):%Y-%m-%d %H:%M}" if last_seen else "n/a"
    table_suffix = "" if options.mode == "count" else f" ({unit})"

    tiles = [
        (f"All {unit}", lifetime.total),
        (f"{unit_title} sent", lifetime.sent),
        (f"{unit_title} received", lifetime.received),
        (f"Last {days} days", window.total),
        ("Sent in window", window.sent),
        ("Received in window", window.received),
    ]
    tiles_html = "".join(
        f'<div class="stat"><span class="label">{escape(label)}</span>'
        f'<span class="value">{format_amount(value)}</span></div>'
        for label, value in tiles
    )

    with timings.phase("Pie charts"):
        pies = [
            build_pie_svg(
                f"Total {unit} by contact",
                "Lifetime total, grouped to the top contacts plus Other.",
                pie_items(lifetime_stats, top_n, colors, window=False),
                lifetime.total,
                unit,
            ),
            build_pie_svg(
                f"{unit_title} by contact in the last {days} days",
                "Rolling window ending now, grouped to the top contacts plus Other.",
                pie_items(window_stats, top_n, colors, window=True),
                window.total,
                unit,
            ),
        ]
    with timings.phase("Line chart"):
        line_chart = build_cumulative_line_chart(
            lifetime_stats,
            colors=colors,
            top_n=top_n,
            include_all=options.include_all,
            log_scale=options.log_scale,
            unit=unit,
        )
    with timings.phase("Tables"):
        tables = [
            render_table(f"Lifetime totals{table_suffix}", lifetime_stats, options.mode),
            render_table(
                f"Last {days} days{table_suffix}", window_stats, options.mode, window=True
            ),
        ]
    sections = [*pies, line_chart, *tables]

    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Signal backup statistics</title>
    <style>
{STYLESHEET_PATH.read_text(encoding="utf-8")}
    </style>
  </head>
  <body>
    <main>
      <section class="hero">
        <h1>Signal message statistics</h1>
        <p>Backup total: {lifetime.messages:,} messages across {len(lifetime_stats):,} contacts.</p>
        <p>Export range: {earliest} to {latest}. Rolling window: last {days} days.</p>
        <p>Weighting ({escape(options.mode)}): {escape(metric.description)}</p>
        <div class="stats-grid">{tiles_html}</div>
      </section>
      <section class="content">
        {''.join(sections)}
      </section>
    </main>
  </body>
</html>
"""


def _sum_totals(stats: list[ContactStats], window: bool) -> Totals:
    summed = Totals()
    for stat in stats:
        totals = stat.totals(window)
        summed.total += totals.total
        summed.sent += totals.sent
        summed.received += totals.received
        summed.messages += totals.messages
        summed.characters += totals.characters
    return summed


def pie_items(
    stats: list[ContactStats], top_n: int, colors: dict[str, str], window: bool
) -> list[tuple[str, float, str]]:
    """(label, value, color) for the top contacts, plus a gray Other slice for the rest."""
    items = [(s.label, s.totals(window).total, colors[s.recipient_id]) for s in stats[:top_n]]
    other_total = sum(s.totals(window).total for s in stats[top_n:])
    if other_total:
        items.append(("Other", other_total, OTHER_COLOR))
    return items


def build_pie_svg(
    title: str, subtitle: str, items: list[tuple[str, float, str]], total: float, unit: str
) -> str:
    header = f"<h2>{escape(title)}</h2><p class=\"muted\">{escape(subtitle)}</p>"
    if total == 0:
        return (
            f'<section class="chart-card">{header}'
            '<div class="empty-state">No messages in this range.</div></section>'
        )

    cx, cy, radius = 185, 180, 130
    svg = [f'<svg viewBox="0 0 {2 * cx} {2 * cy}" role="img" aria-label="{escape(title)}">']
    start_angle = -90.0
    for _, value, color in items:
        if value <= 0:
            continue
        angle = value / total * 360.0
        if angle >= 359.999:
            # An arc from a point back to itself draws nothing, so a full pie is a circle.
            svg.append(f'<circle cx="{cx}" cy="{cy}" r="{radius}" fill="{color}" />')
            continue
        end_angle = start_angle + angle
        start_x = cx + radius * math.cos(math.radians(start_angle))
        start_y = cy + radius * math.sin(math.radians(start_angle))
        end_x = cx + radius * math.cos(math.radians(end_angle))
        end_y = cy + radius * math.sin(math.radians(end_angle))
        large_arc = 1 if angle > 180 else 0
        svg.append(
            f'<path d="M {cx} {cy} L {start_x:.2f} {start_y:.2f} '
            f'A {radius} {radius} 0 {large_arc} 1 {end_x:.2f} {end_y:.2f} Z" '
            f'fill="{color}" stroke="white" stroke-width="2" />'
        )
        start_angle = end_angle

    total_text = format_amount(total)
    hole_radius = 56
    svg.append(f'<circle cx="{cx}" cy="{cy}" r="{hole_radius}" fill="{HOLE_COLOR}" />')
    # Long totals don't fit in the hole, so they get a solid box behind them. SVG can't fit a
    # box to its text, so the width is estimated from the font sizes in report.css (28px bold
    # total, 13px label), generously: about 0.6em per digit, half that per comma.
    total_width = sum(0.3 if character == "," else 0.6 for character in total_text) * 28
    box_width = max(total_width, len(unit) * 0.55 * 13) + 24
    if box_width > 2 * hole_radius:  # a narrower box would poke out of the hole at its corners
        svg.append(
            f'<rect class="center-box" x="{cx - box_width / 2:.1f}" y="{cy - 38}" '
            f'width="{box_width:.1f}" height="68" rx="12" fill="{HOLE_COLOR}" />'
        )
    svg.append(
        f'<text x="{cx}" y="{cy - 6}" text-anchor="middle" class="center-total">'
        f"{total_text}</text>"
    )
    svg.append(
        f'<text x="{cx}" y="{cy + 18}" text-anchor="middle" class="center-label">'
        f"{escape(unit)}</text>"
    )
    svg.append("</svg>")

    legend = "".join(
        f'<li><span class="swatch" style="background:{color}"></span>'
        f'<span class="legend-label">{escape(label)}</span>'
        f'<span class="legend-value">{format_amount(value)} ({percent(value, total)})</span></li>'
        for label, value, color in items
    )
    return f"""
    <section class="chart-card">
      {header}
      <div class="chart-grid">
        {''.join(svg)}
        <ul class="legend">{legend}</ul>
      </div>
    </section>
    """


def ratio_text(mode: str, totals: Totals) -> str:
    """Per-contact ratio column: average message length, or information per character."""
    if mode == "length":
        return f"{totals.characters / totals.messages:.1f}" if totals.messages else "-"
    if mode == "information":
        return f"{totals.total * 8 / totals.characters:.2f}" if totals.characters else "-"
    return ""


def render_table(title: str, stats: list[ContactStats], mode: str, window: bool = False) -> str:
    metric = METRICS[mode]
    columns = ["Contact", "Type"]
    if mode != "count":
        columns.append("Messages")
    columns += ["Total", "Sent", "Received", "Share"]
    if metric.ratio_heading:
        columns.append(metric.ratio_heading)
    columns += ["First", "Last"]

    section_total = sum(stat.totals(window).total for stat in stats)
    rows = []
    for stat in stats:
        totals = stat.totals(window)
        if not totals.messages:
            continue
        cells = [escape(stat.label), escape(stat.kind)]
        if mode != "count":
            cells.append(f"{totals.messages:,}")
        cells += [
            format_amount(totals.total),
            format_amount(totals.sent),
            format_amount(totals.received),
            percent(totals.total, section_total),
        ]
        if metric.ratio_heading:
            cells.append(ratio_text(mode, totals))
        cells += [f"{stat.first_seen:%Y-%m-%d %H:%M}", f"{stat.last_seen:%Y-%m-%d %H:%M}"]
        rows.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")

    if not rows:
        rows.append(
            f'<tr><td colspan="{len(columns)}" class="muted">No messages in this range.</td></tr>'
        )
    head = "".join(f"<th>{escape(column)}</th>" for column in columns)
    return f"""
    <section class="table-card">
      <h2>{escape(title)}</h2>
      <table>
        <thead><tr>{head}</tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
      <p class="muted">Total {escape(metric.unit)} in this section: {format_amount(section_total)}</p>
    </section>
    """
