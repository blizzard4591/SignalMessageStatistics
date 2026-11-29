# SPDX-License-Identifier: GPL-3.0-or-later
"""Small helpers shared by the HTML report and its chart."""

from __future__ import annotations

import json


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
