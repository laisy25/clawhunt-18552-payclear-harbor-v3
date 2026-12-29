"""The provided Mojaloop source/case snapshot must remain recognizable."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor" / "mojaloop" / "central-settlement"


def test_mojaloop_upstream_snapshot_is_present() -> None:
    facade = (VENDOR / "src/models/settlementWindow/facade.js").read_text(encoding="utf-8")
    tests = (VENDOR / "test/unit/models/settlementWindow/facade.test.js").read_text(encoding="utf-8")
    assert "ledgerTotal.balanced == null" in facade
    assert "Debits and credits are not balanced" in facade
    assert "debit/credit not balanced" in tests
    assert "Apache License, Version 2.0" in (VENDOR / "LICENSE.md").read_text(encoding="utf-8")


def test_mojaloop_regression_case_has_pinned_provenance() -> None:
    case = json.loads((VENDOR / "cases/unbalanced.json").read_text(encoding="utf-8"))
    assert case["upstream"]["project"] == "mojaloop/central-settlement"
    assert case["upstream"]["commit"] == "60ecdc261223cbb38d9c2e41dae9cd78488c7acf"
    assert case["upstream"]["test_line"] == 821
    assert case["aggregation_returned_no_row"] is False
