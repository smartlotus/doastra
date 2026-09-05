"""Shared pytest configuration for tests/spatial.

Adds NEW_ROOT/src to sys.path so pytest can import the ``spatial`` package
when run from NEW_ROOT (the launcher enforces cwd=NEW_ROOT anyway). Does not
touch the global PYTHONPATH or any old test configuration.
"""

from __future__ import annotations

import sys
from pathlib import Path

NEW_ROOT = Path(__file__).resolve().parents[2]
SRC = NEW_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
