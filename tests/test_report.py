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
from signal_analysis.formatting import series_color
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
        svg = build_pie_svg("Title", "Subtitle", [("Only contact", 5)], 5, "messages")
        self.assertIn('r="130"', svg)
        self.assertNotIn("<path", svg)

    def test_combined_line_does_not_shift_contact_colors(self) -> None:
        html = self.report("count", include_all=True, top_n=3)
        chart = html.split('id="chart-inner"')[1]
        legend = dict(
            (label, color)
            for color, label in re.findall(r'fill="(#\w{6})"/><text [^>]*>([^<]+)</text>', chart)
        )
        # Contacts keep their pie-chart colors; the combined line gets its own.
        self.assertEqual(legend["Mia Meow"], series_color(0))
        self.assertEqual(legend["Charlie Chatty"], series_color(1))
        self.assertNotIn(legend["All Contacts (Combined)"], {series_color(i) for i in range(3)})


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

    def test_missing_export_is_an_error_message_not_a_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                status = analyze_signal_backup.main(["--data-dir", directory])
        self.assertEqual(status, 1)
        self.assertIn("No Signal export found", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
