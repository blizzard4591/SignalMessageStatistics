# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import unittest

import support  # noqa: F401  (puts the project on sys.path)
from signal_analysis.colors import (
    COMBINED_COLOR,
    CONTACT_COLORS,
    OTHER_COLOR,
    assign_contact_colors,
)

LIFETIME_12 = [f"l{index}" for index in range(12)]


class AssignContactColorsTest(unittest.TestCase):
    def test_lifetime_contacts_take_colors_in_order(self) -> None:
        colors = assign_contact_colors(["a", "b", "c"], [])
        self.assertEqual([colors[c] for c in "abc"], list(CONTACT_COLORS[:3]))

    def test_contacts_keep_their_color_when_their_rank_changes(self) -> None:
        self.assertEqual(
            assign_contact_colors(["a", "b", "c"], ["c", "a"]),
            assign_contact_colors(["a", "b", "c"], []),
        )

    def test_window_only_contacts_get_colors_nobody_uses(self) -> None:
        colors = assign_contact_colors(["a", "b"], ["x", "a", "y"])
        self.assertEqual(colors["x"], CONTACT_COLORS[2])
        self.assertEqual(colors["y"], CONTACT_COLORS[3])

    def test_full_palette_borrows_from_least_prominent_absent_contact(self) -> None:
        colors = assign_contact_colors(LIFETIME_12, ["l0", "new", "l11"])
        # l11 is in the window chart, so its color is off limits; l10 is the next candidate.
        self.assertEqual(colors["new"], colors["l10"])

    def test_no_color_repeats_within_a_chart(self) -> None:
        window = ["l0", "l3", "l7", *(f"new{index}" for index in range(9))]
        colors = assign_contact_colors(LIFETIME_12, window)
        self.assertEqual(len({colors[contact] for contact in window}), len(window))
        self.assertEqual(len({colors[contact] for contact in LIFETIME_12}), 12)

    def test_reserved_colors_are_not_contact_colors(self) -> None:
        self.assertNotIn(OTHER_COLOR, CONTACT_COLORS)
        self.assertNotIn(COMBINED_COLOR, CONTACT_COLORS)


if __name__ == "__main__":
    unittest.main()
