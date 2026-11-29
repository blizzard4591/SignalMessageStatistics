# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared test setup. Run the tests with: python -m unittest discover tests"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fake_export import write_fake_export  # noqa: E402
from signal_analysis.export import Export, load_export  # noqa: E402


def load_fake_export(**kwargs: object) -> Export:
    """Generate the fake export from fake_export.py and load it."""
    with tempfile.TemporaryDirectory() as directory:
        return load_export(write_fake_export(Path(directory), **kwargs).parent)
