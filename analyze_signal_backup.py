# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate message statistics from a Signal backup export.

The work is done by the signal_analysis package next to this script; this file handles the
command line and the terminal summary.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from signal_analysis.export import Export, load_export
from signal_analysis.formatting import format_amount
from signal_analysis.report import ReportOptions, build_html_report
from signal_analysis.stats import METRICS, ContactStats, aggregate_stats, ranked
from signal_analysis.timing import Timings


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(r"U:\SignalBackups"),
        help=(
            "Folder containing main.jsonl, or messages.json and recipients.csv. "
            "A single signal-export-* child folder is detected automatically."
        ),
    )
    parser.add_argument(
        "--days",
        type=int,
        default=14,
        help="Rolling window size in days for the second report.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=(
            "HTML report output path. Defaults to signal_stats/signal_backup_report.html, "
            "with the mode appended for --mode length and --mode information."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=sorted(METRICS),
        default="count",
        help=(
            "How to weight each message: count (every message is 1), length (characters "
            "of text), or information (how much new text a message contains, so spam such "
            "as 'meow' or 'Mauuuuu' counts for almost nothing)."
        ),
    )
    parser.add_argument(
        "--top",
        type=int,
        default=12,
        help=(
            "Number of contacts shown individually in the pie charts and the line chart; "
            "the pie charts group the rest into Other."
        ),
    )
    parser.add_argument(
        "--include-all",
        action="store_true",
        help="Include a cumulative line for all contacts combined.",
    )
    parser.add_argument(
        "--log-scale",
        action="store_true",
        help="Use a logarithmic scale for the Y axis in the line chart.",
    )
    args = parser.parse_args(argv)
    if args.days < 0:
        parser.error("--days must be zero or greater")
    if args.top < 1:
        parser.error("--top must be one or greater")
    return args


def default_output(mode: str) -> Path:
    suffix = "" if mode == "count" else f"_{mode}"
    return Path("signal_stats") / f"signal_backup_report{suffix}.html"


def safe_terminal_text(text: str) -> str:
    return "".join(character if character.isprintable() else "?" for character in text)


def print_summary(export: Export, stats: list[ContactStats], days: int, mode: str) -> None:
    unit = METRICS[mode].unit
    print(f"Read {export.format} export from {export.path}")
    print(f"Backup messages: {sum(stat.lifetime.messages for stat in stats):,}")
    print(f"Contacts with messages: {len(stats):,}")
    if mode != "count" and not any(stat.lifetime.characters for stat in stats):
        print(f"Warning: no message text found, so every contact has 0 {unit}.")

    for window, period in ((False, "Lifetime"), (True, f"Last {days} days")):
        sent = sum(stat.totals(window).sent for stat in stats)
        received = sum(stat.totals(window).received for stat in stats)
        print(f"{period} {unit} sent/received: {format_amount(sent)}/{format_amount(received)}")
    for window, period in ((False, "lifetime contacts"), (True, f"contacts in last {days} days")):
        print(f"Top {period} by {unit}:")
        for stat in ranked(stats, window)[:10]:
            totals = stat.totals(window)
            print(
                f"  {safe_terminal_text(stat.label)}: {format_amount(totals.total)} total "
                f"({format_amount(totals.sent)} sent, {format_amount(totals.received)} received)"
            )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    timings = Timings()
    try:
        with timings.phase("Load export"):
            export = load_export(args.data_dir)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    stats = aggregate_stats(export, args.days, args.mode, timings=timings)
    options = ReportOptions(
        mode=args.mode,
        days=args.days,
        top_n=args.top,
        include_all=args.include_all,
        log_scale=args.log_scale,
    )
    with timings.phase("Build report"):
        html = build_html_report(stats, options, timings)
    output = args.output or default_output(args.mode)
    with timings.phase("Write report"):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(html, encoding="utf-8")

    print(f"Wrote report to {output}")
    print_summary(export, stats, args.days, args.mode)
    print(f"Time spent ({args.mode} mode):")
    for line in timings.lines():
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
