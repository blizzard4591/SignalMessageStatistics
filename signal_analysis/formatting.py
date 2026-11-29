"""Small helpers shared by the HTML report and its chart."""

from __future__ import annotations

import json

PALETTE = (
    "#0F766E",
    "#2563EB",
    "#EA580C",
    "#7C3AED",
    "#DB2777",
    "#059669",
    "#D97706",
    "#DC2626",
    "#4F46E5",
    "#0891B2",
    "#9333EA",
    "#16A34A",
    "#6B7280",
)


def series_color(index: int) -> str:
    """Color of the index-th contact; pie charts and the line chart use the same order."""
    return PALETTE[index % len(PALETTE)]


def format_amount(value: float) -> str:
    return f"{round(value):,}"


def percent(value: float, total: float) -> str:
    if total == 0:
        return "0.0%"
    return f"{value / total * 100:.1f}%"


def short_label(label: str, limit: int = 20) -> str:
    return label if len(label) <= limit else f"{label[: limit - 1]}..."


def json_for_script(data: object) -> str:
    """Serialize data for embedding in a <script> element.

    Contact names are chosen by the contacts themselves, so a name containing "</script>"
    must not be able to end the element early.
    """
    return json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
