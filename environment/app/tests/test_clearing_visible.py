from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "clearing", *args],
        capture_output=True,
        text=True,
    )


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    fees = tmp_path / "fees.yaml"
    _write(
        fees,
        """version: 1
cutoff_utc: "17:00:00"
fee_account: "CLEARING_FEES"
currencies:
  USD:
    rate_bps: 250
    fixed_minor: 30
    min_minor: 0
    max_minor: 5000
""",
    )
    transfers = tmp_path / "transfers.csv"
    _write(
        transfers,
        "window,transfer_id,revision,currency,gross,payer,payee,occurred_at\n"
        "2026-02-02,T-100,1,USD,100.00,PAYER-A,PAYEE-B,2026-02-02T12:00:00Z\n",
    )
    positions = tmp_path / "positions.csv"
    _write(
        positions,
        "window,transfer_id,revision,currency,role,participant,amount\n"
        "2026-02-02,T-100,1,USD,PAYER,PAYER-A,-100.00\n"
        "2026-02-02,T-100,1,USD,PAYEE,PAYEE-B,100.00\n",
    )
    return fees, transfers, positions


def test_cli_help() -> None:
    result = _run("--help")
    assert result.returncode == 0
    for command in (
        "ingest",
        "close",
        "reconcile",
        "seal",
        "verify",
        "recover",
        "dispatch",
        "gateway-verify",
        "migrate",
        "mojaloop-check",
    ):
        assert command in result.stdout


def test_single_window_happy_path(tmp_path: Path) -> None:
    fees, transfers, positions = _fixture(tmp_path)
    state = tmp_path / "state"
    out = tmp_path / "out"
    ingest = _run(
        "ingest",
        "--state",
        str(state),
        "--window",
        "2026-02-02",
        "--transfers",
        str(transfers),
        "--positions",
        str(positions),
        "--fees",
        str(fees),
    )
    assert ingest.returncode == 0, ingest.stderr
    close = _run(
        "close",
        "--state",
        str(state),
        "--window",
        "2026-02-02",
        "--fees",
        str(fees),
        "--out",
        str(out),
    )
    assert close.returncode == 0, close.stderr
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["window"] == "2026-02-02"
    assert isinstance(manifest["run_id"], str) and manifest["run_id"]
    positions_doc = json.loads((out / "positions.json").read_text(encoding="utf-8"))
    assert positions_doc["currency_totals"] == [{"currency": "USD", "net_minor": 0}]
    assert sum(item["net_minor"] for item in positions_doc["positions"]) == 0
    ledger = json.loads((out / "ledger.json").read_text(encoding="utf-8"))
    assert len(ledger["entries"]) == 1
    assert ledger["entries"][0]["target_fee_minor"] == 280
    assert json.loads((out / "breaks.json").read_text(encoding="utf-8")) == []
