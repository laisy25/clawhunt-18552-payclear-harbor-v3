"""Smoke tests for the provided downstream settlement gateway."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from settlement_gateway.store import PROTOCOL, payload_sha256


def _batch(batch_id: str, window: str, run_id: str) -> dict:
    batch = {
        "protocol": PROTOCOL,
        "batch_id": batch_id,
        "window": window,
        "run_id": run_id,
        "currency_totals": [{"currency": "USD", "net_minor": 0}],
        "postings": [
            {"currency": "USD", "participant": "CLEARING_FEES", "net_minor": 280},
            {"currency": "USD", "participant": "PAYEE-B", "net_minor": 9720},
            {"currency": "USD", "participant": "PAYER-A", "net_minor": -10000},
        ],
    }
    batch["payload_sha256"] = payload_sha256(batch)
    return batch


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "settlement_gateway", *args],
        capture_output=True,
        text=True,
    )


def test_gateway_applies_a_batch_and_duplicate_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "gateway.db"
    spool = tmp_path / "spool"
    outbox = spool / "outbox"
    outbox.mkdir(parents=True)
    batch = _batch("2026-04-01-run", "2026-04-01", "run")
    instruction = outbox / "2026-04-01-run.json"
    instruction.write_text(json.dumps(batch), encoding="utf-8")
    assert _run("init", "--db", str(db)).returncode == 0
    first = _run("run", "--db", str(db), "--spool", str(spool), "--once")
    assert first.returncode == 0, first.stderr
    assert json.loads(first.stdout)["acks"][0]["status"] == "APPLIED"
    assert not instruction.exists()

    instruction.write_text(json.dumps(batch), encoding="utf-8")
    second = _run("run", "--db", str(db), "--spool", str(spool), "--once")
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout)["acks"][0]["status"] == "DUPLICATE"
    exported = json.loads(_run("export", "--db", str(db)).stdout)
    balances = {
        (item["currency"], item["participant"]): item["net_minor"]
        for item in exported["accounts"]
    }
    assert balances[("USD", "PAYER-A")] == -10000
    assert balances[("USD", "PAYEE-B")] == 9720
    assert balances[("USD", "CLEARING_FEES")] == 280
