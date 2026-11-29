# SPDX-License-Identifier: GPL-3.0-or-later
"""How long each step of a run took, so it's clear what makes a mode slow."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter

from .formatting import percent


class Timings:
    """Wall-clock seconds per named phase. Phases can nest, and repeating one adds to it."""

    def __init__(self) -> None:
        self._seconds: dict[str, float] = {}  # in the order the phases first started
        self._depths: dict[str, int] = {}
        self._depth = 0

    @contextmanager
    def phase(self, name: str) -> Iterator[None]:
        self._seconds.setdefault(name, 0.0)
        self._depths.setdefault(name, self._depth)
        self._depth += 1
        start = perf_counter()
        try:
            yield
        finally:
            self._seconds[name] += perf_counter() - start
            self._depth -= 1

    def lines(self) -> list[str]:
        """One line per phase, nested phases indented under their parent, then the total."""
        total = sum(seconds for name, seconds in self._seconds.items() if not self._depths[name])
        labels = {name: "  " * depth + name for name, depth in self._depths.items()}
        width = max(len(label) for label in [*labels.values(), "Total"])
        lines = [
            f"  {labels[name]:<{width}}  {seconds:7.2f} s  {percent(seconds, total):>6}"
            for name, seconds in self._seconds.items()
        ]
        lines.append(f"  {'Total':<{width}}  {total:7.2f} s")
        return lines
