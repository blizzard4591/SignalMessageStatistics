# SPDX-License-Identifier: GPL-3.0-or-later
"""One color per contact, shared by every chart in the report."""

from __future__ import annotations

from collections.abc import Sequence

# Handed out in this order, so the most prominent contacts get the first colors.
CONTACT_COLORS = (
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
)
OTHER_COLOR = "#6B7280"  # the "Other" pie slice
COMBINED_COLOR = "#111827"  # the all-contacts line


def assign_contact_colors(lifetime: Sequence[str], window: Sequence[str]) -> dict[str, str]:
    """Map recipient ids to colors, so a contact looks the same in every chart.

    lifetime and window are the ids shown individually in the lifetime and the last-N-days
    charts, heaviest first. Lifetime contacts take the colors in order. Contacts that are only
    in the window chart take colors nobody uses; once those run out, they borrow the color of
    a lifetime contact missing from the window chart, least prominent first. Either way no
    color appears twice within one chart.
    """
    colors = {
        contact: CONTACT_COLORS[index % len(CONTACT_COLORS)]
        for index, contact in enumerate(lifetime)
    }
    in_window = set(window)
    taken_in_window = {colors[contact] for contact in window if contact in colors}
    unused = [color for color in CONTACT_COLORS if color not in colors.values()]
    borrowable = [colors[contact] for contact in reversed(lifetime) if contact not in in_window]
    spare = [color for color in dict.fromkeys(unused + borrowable) if color not in taken_in_window]

    newcomers = [contact for contact in window if contact not in colors]
    for index, contact in enumerate(newcomers):
        # Only with --top above the palette size can the spare colors run out.
        colors[contact] = spare[index] if index < len(spare) else CONTACT_COLORS[index % len(CONTACT_COLORS)]
    return colors
