# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive SVG chart of each top contact's running total over time.

The SVG is drawn here; hover tooltips and drag-to-zoom live in line_chart.js, which reads
its data from a JSON block next to the chart.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from html import escape
from pathlib import Path

from .colors import COMBINED_COLOR
from .formatting import json_for_script, short_label
from .stats import ContactStats

SCRIPT_PATH = Path(__file__).with_name("line_chart.js")

WIDTH, HEIGHT = 1060, 430
LEFT, RIGHT, TOP, BOTTOM = 72, 186, 24, 54
PLOT_WIDTH = WIDTH - LEFT - RIGHT
PLOT_HEIGHT = HEIGHT - TOP - BOTTOM
COMBINED_LABEL = "All Contacts (Combined)"
AXIS_TEXT = 'font-size="11" fill="#6b7280"'


@dataclass
class Series:
    label: str
    color: str
    points: list[tuple[datetime, float]]  # (time, running total), in time order


def running_totals(events: Iterable[tuple[datetime, float]]) -> list[tuple[datetime, float]]:
    """Turn (time, weight) events into (time, accumulated weight), in time order."""
    totals: list[tuple[datetime, float]] = []
    accumulated = 0.0
    for timestamp, weight in sorted(events, key=lambda event: event[0]):
        accumulated += weight
        totals.append((timestamp, accumulated))
    return totals


def build_cumulative_line_chart(
    stats: list[ContactStats],
    *,
    colors: Mapping[str, str],
    top_n: int,
    include_all: bool = False,
    log_scale: bool = False,
    unit: str = "messages",
) -> str:
    """stats must be ranked heaviest first; colors maps their recipient ids to colors."""
    contacts = [stat for stat in stats if stat.events and stat.lifetime.total > 0]
    series = [
        Series(short_label(stat.label), colors[stat.recipient_id], running_totals(stat.events))
        for stat in contacts[:top_n]
    ]
    if include_all and contacts:
        combined = running_totals(event for stat in contacts for event in stat.events)
        series.insert(0, Series(COMBINED_LABEL, COMBINED_COLOR, combined))
    if not series:
        return ""

    timestamps = [timestamp for line in series for timestamp, _ in line.points]
    chart_start, chart_end = min(timestamps), max(timestamps)
    span = (chart_end - chart_start).total_seconds()
    if span == 0:
        return ""
    max_total = max(line.points[-1][1] for line in series)
    log_max = math.log10(max_total) if log_scale and max_total > 1 else 1.0

    def x_position(timestamp: datetime) -> float:
        return LEFT + (timestamp - chart_start).total_seconds() / span * PLOT_WIDTH

    def y_position(total: float) -> float:
        if log_scale:
            return TOP + PLOT_HEIGHT * (1 - math.log10(max(total, 1)) / log_max)
        return TOP + PLOT_HEIGHT * (1 - total / max_total)

    svg = [
        f'<svg id="cumulative-line-chart-svg" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        f'aria-label="Accumulated {escape(unit)} over time" '
        'style="user-select:none;-webkit-user-select:none;">',
        '<g id="chart-axes">',
        f'<rect x="{LEFT}" y="{TOP}" width="{PLOT_WIDTH}" height="{PLOT_HEIGHT}" '
        'fill="rgba(255,255,255,0.45)" rx="6"/>',
        *_y_axis(max_total, log_scale, y_position),
        *_x_axis(chart_start, chart_end, x_position),
        f'<line x1="{LEFT}" y1="{TOP}" x2="{LEFT}" y2="{TOP + PLOT_HEIGHT}" '
        'stroke="rgba(31,41,55,0.2)" stroke-width="1.5"/>',
        f'<line x1="{LEFT}" y1="{TOP + PLOT_HEIGHT}" x2="{LEFT + PLOT_WIDTH}" '
        f'y2="{TOP + PLOT_HEIGHT}" stroke="rgba(31,41,55,0.2)" stroke-width="1.5"/>',
        "</g>",
        # Drag-to-zoom changes this inner viewBox; the axes above stay put.
        f'<svg id="chart-inner" x="{LEFT}" y="{TOP}" width="{PLOT_WIDTH}" '
        f'height="{PLOT_HEIGHT}" viewBox="{LEFT} {TOP} {PLOT_WIDTH} {PLOT_HEIGHT}" '
        'preserveAspectRatio="none">',
    ]
    for line in series:
        points = " ".join(
            f"{x_position(timestamp):.1f},{y_position(total):.1f}"
            for timestamp, total in line.points
        )
        svg.append(
            f'<polyline points="{points}" fill="none" stroke="{line.color}" '
            'stroke-width="2" stroke-linejoin="round" stroke-linecap="round" '
            'opacity="0.9" vector-effect="non-scaling-stroke"/>'
        )
    svg.append("</svg>")

    legend_x = LEFT + PLOT_WIDTH + 16
    for index, line in enumerate(series):
        legend_y = TOP + index * 26
        svg.append(
            f'<rect x="{legend_x}" y="{legend_y}" width="12" height="12" rx="3" '
            f'fill="{line.color}"/>'
        )
        svg.append(
            f'<text x="{legend_x + 16}" y="{legend_y + 10}" font-size="12" '
            f'fill="#374151">{escape(line.label)}</text>'
        )
    svg.append("</svg>")

    config = {
        "plot": {"left": LEFT, "top": TOP, "width": PLOT_WIDTH, "height": PLOT_HEIGHT},
        "maxTotal": max_total,
        "logScale": log_scale,
        "logMax": log_max,
        "start": chart_start.timestamp() * 1000,
        "span": span * 1000,
        "series": [
            {"label": line.label, "color": line.color, "points": _hover_points(line, x_position)}
            for line in series
        ],
    }
    count = len(series) - (1 if include_all else 0)
    return f"""
    <section class="chart-card">
      <h2>Accumulated {escape(unit)} over time</h2>
      <p class="muted">Top {count} contacts by total {escape(unit)} &mdash; running total per contact plotted over time. Drag to zoom, double-click to reset.</p>
      {''.join(svg)}
      <script type="application/json" id="line-chart-data">{json_for_script(config)}</script>
      <script>{SCRIPT_PATH.read_text(encoding="utf-8")}</script>
    </section>
    """


def _y_axis(max_total: float, log_scale: bool, y_position: Callable[[float], float]) -> list[str]:
    if log_scale:
        values = [10**power for power in range(math.ceil(math.log10(max(max_total, 1))) + 1)]
    else:
        values = sorted({round(max_total * step / 5) for step in range(6)})

    parts = []
    for value in values:
        y = y_position(value)
        if y < TOP:
            continue
        parts.append(
            f'<line x1="{LEFT}" y1="{y:.1f}" x2="{LEFT + PLOT_WIDTH}" y2="{y:.1f}" '
            'stroke="rgba(31,41,55,0.1)" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{LEFT - 6}" y="{y + 4:.1f}" text-anchor="end" {AXIS_TEXT}>{value:,}</text>'
        )
    return parts


def _x_axis(start: datetime, end: datetime, x_position: Callable[[datetime], float]) -> list[str]:
    """A faint line at every month start, labelled at most about ten times."""
    ticks = []
    tick = start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    while tick <= end:
        if tick >= start:
            ticks.append(tick)
        tick = tick.replace(year=tick.year + tick.month // 12, month=tick.month % 12 + 1)

    interval = next((months for months in (1, 2, 3, 6) if len(ticks) / months <= 10), 12)
    label_format = "%b %Y" if interval >= 6 else "%b '%y"
    parts = []
    for index, tick in enumerate(ticks):
        x = x_position(tick)
        parts.append(
            f'<line x1="{x:.1f}" y1="{TOP}" x2="{x:.1f}" y2="{TOP + PLOT_HEIGHT}" '
            'stroke="rgba(31,41,55,0.07)" stroke-width="1"/>'
        )
        if index % interval == 0:
            parts.append(
                f'<text x="{x:.1f}" y="{TOP + PLOT_HEIGHT + 18}" text-anchor="middle" '
                f"{AXIS_TEXT}>{tick.strftime(label_format)}</text>"
            )
    return parts


def _hover_points(line: Series, x_position: Callable[[datetime], float]) -> list[list[float]]:
    """[x, time in ms, running total], about one per horizontal pixel plus the last point."""
    kept: list[list[float]] = []
    last_x = -2.0
    for index, (timestamp, total) in enumerate(line.points):
        x = round(x_position(timestamp), 1)
        if x - last_x >= 1.0 or index == len(line.points) - 1:
            kept.append([x, timestamp.timestamp() * 1000, round(total)])
            last_x = x
    return kept
