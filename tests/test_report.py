# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import contextlib
import io
import re
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from support import load_fake_export
from fake_export import SECRET_MARKER, write_fake_export
import analyze_signal_backup
from signal_analysis.colors import COMBINED_COLOR, OTHER_COLOR
from signal_analysis.report import ReportOptions, build_html_report, build_pie_svg
from signal_analysis.stats import METRICS, aggregate_stats


class ReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.export = load_fake_export()

    def report(self, mode: str, **options: object) -> str:
        stats = aggregate_stats(self.export, 14, mode)
        return build_html_report(stats, ReportOptions(mode=mode, **options))

    def test_report_never_contains_message_text(self) -> None:
        for mode in METRICS:
            with self.subTest(mode=mode):
                html = self.report(mode, include_all=True)
                self.assertIn(METRICS[mode].unit, html)
                self.assertNotIn(SECRET_MARKER, html)
                self.assertNotIn("umbrella", html)  # from the chain letter

    def test_contact_names_cannot_break_out_of_the_chart_script(self) -> None:
        stats = aggregate_stats(self.export, 14, "count")
        stats[0] = replace(stats[0], label="</script><script>alert(1)</script>")
        html = build_html_report(stats, ReportOptions())
        self.assertNotIn("<script>alert(1)", html)

    def test_single_contact_fills_the_whole_pie(self) -> None:
        svg = build_pie_svg("Title", "Subtitle", [("Only contact", 5, "#0F766E")], 5, "messages")
        self.assertIn('r="130"', svg)
        self.assertNotIn("<path", svg)

    def test_long_totals_sit_on_a_box_wider_than_the_hole(self) -> None:
        items = [("A", 3_000_000, "#0F766E"), ("B", 465_749, "#2563EB")]
        svg = build_pie_svg("Title", "Subtitle", items, 3_465_749, "characters")
        width = float(re.search(r'class="center-box" [^>]*width="([\d.]+)"', svg).group(1))
        self.assertGreater(width, 2 * 56)
        # Drawn after the slices, so on top of them.
        self.assertGreater(svg.index("center-box"), svg.rindex("<path"))

    def test_short_totals_need_no_box(self) -> None:
        items = [("A", 4_000, "#0F766E"), ("B", 653, "#2563EB")]
        svg = build_pie_svg("Title", "Subtitle", items, 4_653, "messages")
        self.assertNotIn("center-box", svg)

    @staticmethod
    def legends(html: str) -> list[dict[str, str]]:
        """Label -> color for each chart: lifetime pie, window pie, line chart."""
        pies = html.split("<h2>")[1:3]
        pie_legends = [
            {
                label: color
                for color, label in re.findall(
                    r'background:(#\w{6})"></span><span class="legend-label">([^<]+)<', pie
                )
            }
            for pie in pies
        ]
        line_chart = html.split('id="chart-inner"')[1]
        line_legend = {
            label: color
            for color, label in re.findall(r'fill="(#\w{6})"/><text [^>]*>([^<]+)</text>', line_chart)
        }
        return [*pie_legends, line_legend]

    def test_contacts_have_the_same_color_in_every_chart(self) -> None:
        # In length mode Book Club ranks 4th overall but 3rd in the last 14 days.
        html = self.report("length", top_n=3, include_all=True)
        lifetime, window, line = self.legends(html)
        self.assertEqual(list(lifetime), ["Nora Novelist", "Charlie Chatty", "Carl Copypaste", "Other"])
        self.assertEqual(list(window), ["Nora Novelist", "Charlie Chatty", "Book Club", "Other"])

        for label in ("Nora Novelist", "Charlie Chatty"):
            self.assertEqual(lifetime[label], window[label])
            self.assertEqual(lifetime[label], line[label])
        self.assertEqual(lifetime["Carl Copypaste"], line["Carl Copypaste"])
        self.assertNotIn(window["Book Club"], set(lifetime.values()))
        self.assertEqual(lifetime["Other"], OTHER_COLOR)
        self.assertEqual(window["Other"], OTHER_COLOR)
        self.assertEqual(line["All Contacts (Combined)"], COMBINED_COLOR)


class CommandLineTest(unittest.TestCase):
    def test_writes_report_for_each_mode(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            data_dir = write_fake_export(Path(directory) / "export").parent
            for mode in METRICS:
                with self.subTest(mode=mode):
                    output = Path(directory) / f"{mode}.html"
                    stdout = io.StringIO()
                    with contextlib.redirect_stdout(stdout):
                        status = analyze_signal_backup.main(
                            ["--data-dir", str(data_dir), "--mode", mode, "--output", str(output)]
                        )
                    self.assertEqual(status, 0)
                    self.assertTrue(output.read_text(encoding="utf-8").startswith("<!doctype"))
                    self.assertIn(f"Top lifetime contacts by {METRICS[mode].unit}", stdout.getvalue())
                    self.assertIn(f"Time spent ({mode} mode):", stdout.getvalue())
                    for phase in ("Load export", "Weigh messages", "Line chart", "Total"):
                        self.assertIn(phase, stdout.getvalue())

    def test_missing_export_is_an_error_message_not_a_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                status = analyze_signal_backup.main(["--data-dir", directory])
        self.assertEqual(status, 1)
        self.assertIn("No Signal export found", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
