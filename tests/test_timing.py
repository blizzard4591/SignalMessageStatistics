# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import unittest
from contextlib import AbstractContextManager
from unittest import mock

import support  # noqa: F401  (puts the project on sys.path)
from signal_analysis.timing import Timings


def fake_clock(*readings: float) -> AbstractContextManager[object]:
    """perf_counter returns these readings, one per call."""
    return mock.patch("signal_analysis.timing.perf_counter", side_effect=readings)


class TimingsTest(unittest.TestCase):
    def test_nested_phases_are_indented_and_left_out_of_the_total(self) -> None:
        timings = Timings()
        with fake_clock(0, 1, 2, 3, 10, 12):
            with timings.phase("Load"):
                pass
            with timings.phase("Report"):
                with timings.phase("Chart"):
                    pass
        self.assertEqual(
            [line.split() for line in timings.lines()],
            [
                ["Load", "1.00", "s", "9.1%"],
                ["Report", "10.00", "s", "90.9%"],
                ["Chart", "7.00", "s", "63.6%"],
                ["Total", "11.00", "s"],
            ],
        )
        self.assertTrue(timings.lines()[2].startswith("    Chart"))

    def test_repeated_phases_add_up(self) -> None:
        timings = Timings()
        with fake_clock(0, 1, 5, 7):
            for _ in range(2):
                with timings.phase("Weigh"):
                    pass
        self.assertEqual(timings.lines()[0].split()[:2], ["Weigh", "3.00"])

    def test_a_failing_phase_still_counts(self) -> None:
        timings = Timings()
        with fake_clock(0, 4), self.assertRaises(OSError):
            with timings.phase("Load"):
                raise OSError("missing")
        self.assertEqual(timings.lines()[0].split()[:2], ["Load", "4.00"])


if __name__ == "__main__":
    unittest.main()
