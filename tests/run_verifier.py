"""Verifier entry point that does not trust PYTHONPATH for its own plugins."""

from __future__ import annotations

import os
import sys

# Import the real pytest before putting solver-controlled source on sys.path.
import pytest

sys.path.append("/app/src")
os.environ["CLEARING_PYTHONPATH"] = "/app/src"

raise SystemExit(
    pytest.main(
        [
            "-q",
            "-p",
            "no:cacheprovider",
            "--rootdir=/tests",
            "--tb=short",
            "/tests/test_hidden.py",
            "/tests/tieout_original/tests",
        ]
    )
)
