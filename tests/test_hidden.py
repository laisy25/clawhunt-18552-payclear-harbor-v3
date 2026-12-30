"""Hidden verifier tests for the payment-clearing window refactor."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import settlement_gateway
import yaml
from tieout.money import format_amount

GATEWAY_ROOT = Path(__file__).resolve().parent / "gateway_original"
LEGACY_STATE = Path(__file__).resolve().parent / "fixtures" / "legacy_state.json"
LEGACY_FEES = Path(__file__).resolve().parent / "fixtures" / "legacy_fees.yaml"
MOJALOOP_CASES = Path(__file__).resolve().parent / "fixtures" / "mojaloop"
MOJALOOP_ORIGINAL = Path(__file__).resolve().parent / "mojaloop_original"
MOJALOOP_BASELINE_HASHES = Path(__file__).resolve().parent / "mojaloop_baseline_hashes.json"

HEADER_TRANSFERS = [
    "window",
    "transfer_id",
    "revision",
    "currency",
    "gross",
    "payer",
    "payee",
    "occurred_at",
]
HEADER_POSITIONS = [
    "window",
    "transfer_id",
    "revision",
    "currency",
    "role",
    "participant",
    "amount",
]


def run_cli(
    *args: object, timeout: int = 60, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    child_env = os.environ.copy()
    child_env["PYTHONPATH"] = os.environ.get(
        "CLEARING_PYTHONPATH", os.environ.get("PYTHONPATH", "/app/src")
    )
    if env:
        child_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "clearing", *map(str, args)],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=child_env,
    )


def fees_file(
    path: Path,
    *,
    cutoff: str = "17:00:00",
    account: str = "CLEARING_FEES",
    usd_rate: int = 250,
    usd_fixed: int = 30,
    usd_min: int = 0,
    usd_max: int | None = 5000,
    jpy_rate: int = 100,
) -> Path:
    data = {
        "version": 1,
        "cutoff_utc": cutoff,
        "fee_account": account,
        "currencies": {
            "USD": {
                "rate_bps": usd_rate,
                "fixed_minor": usd_fixed,
                "min_minor": usd_min,
                "max_minor": usd_max,
            },
            "JPY": {
                "rate_bps": jpy_rate,
                "fixed_minor": 0,
                "min_minor": 0,
                "max_minor": None,
            },
        },
    }
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def write_csv(path: Path, header: list[str], rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)
    return path


def batch(
    directory: Path,
    stem: str,
    transfers: list[dict[str, Any]],
    positions: list[dict[str, Any]],
) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    return (
        write_csv(directory / f"{stem}_transfers.csv", HEADER_TRANSFERS, transfers),
        write_csv(directory / f"{stem}_positions.csv", HEADER_POSITIONS, positions),
    )


def transfer(
    window: str,
    tid: str,
    revision: int,
    gross: str,
    *,
    currency: str = "USD",
    payer: str = "PAYER-A",
    payee: str = "PAYEE-B",
    occurred: str | None = None,
) -> dict[str, Any]:
    return {
        "window": window,
        "transfer_id": tid,
        "revision": revision,
        "currency": currency,
        "gross": gross,
        "payer": payer,
        "payee": payee,
        "occurred_at": occurred or f"{window}T12:00:00Z",
    }


def positions(
    window: str,
    tid: str,
    revision: int,
    gross: str,
    *,
    currency: str = "USD",
    payer: str = "PAYER-A",
    payee: str = "PAYEE-B",
) -> list[dict[str, Any]]:
    negative = f"-{gross}" if not gross.startswith("-") else gross
    return [
        {
            "window": window,
            "transfer_id": tid,
            "revision": revision,
            "currency": currency,
            "role": "PAYER",
            "participant": payer,
            "amount": negative,
        },
        {
            "window": window,
            "transfer_id": tid,
            "revision": revision,
            "currency": currency,
            "role": "PAYEE",
            "participant": payee,
            "amount": gross,
        },
    ]


def ingest(
    directory: Path,
    state: Path,
    window: str,
    transfers_path: Path,
    positions_path: Path,
    fees: Path,
) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "ingest",
        "--state",
        state,
        "--window",
        window,
        "--transfers",
        transfers_path,
        "--positions",
        positions_path,
        "--fees",
        fees,
    )


def close(
    directory: Path,
    state: Path,
    window: str,
    fees: Path,
    out: Path,
) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "close",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--out",
        out,
    )


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def tree_digest(path: Path) -> str:
    if not path.exists():
        return "missing"
    digest = hashlib.sha256()
    for item in sorted(p for p in path.rglob("*") if p.is_file()):
        digest.update(str(item.relative_to(path)).encode("utf-8"))
        digest.update(b"\0")
        digest.update(item.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def core_digest(out: Path) -> str:
    digest = hashlib.sha256()
    for name in (
        "manifest.json",
        "positions.json",
        "ledger.json",
        "breaks.json",
    ):
        digest.update(name.encode("utf-8"))
        digest.update((out / name).read_bytes())
    return digest.hexdigest()


def bank_records_from_positions(
    window: str,
    positions: list[dict[str, Any]],
    *,
    value_date: str | None = None,
    status: str = "BOOK",
) -> list[dict[str, Any]]:
    return [
        {
            "currency": item["currency"],
            "amount_minor": item["net_minor"],
            "reference": f"SETTLE-{window}-{item['participant']}",
            "value_date": value_date or window,
            "status": status,
        }
        for item in positions
    ]


def bank_xml(window: str, records: list[dict[str, Any]]) -> str:
    entries = []
    for index, record in enumerate(records, start=1):
        amount = record["amount_minor"]
        direction = "CRDT" if amount >= 0 else "DBIT"
        entries.append(
            f"""      <Ntry>
        <Amt Ccy="{record['currency']}">{format_amount(abs(amount), record['currency'])}</Amt>
        <CdtDbtInd>{direction}</CdtDbtInd>
        <Sts><Cd>{record.get('status', 'BOOK')}</Cd></Sts>
        <BookgDt><Dt>{record['value_date']}</Dt></BookgDt>
        <ValDt><Dt>{record['value_date']}</Dt></ValDt>
        <AcctSvcrRef>BANK-{index:04d}</AcctSvcrRef>
        <AddtlNtryInf>{escape(record['reference'])}</AddtlNtryInf>
      </Ntry>"""
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.054.001.08">
  <BkToCstmrDbtCdtNtfctn>
    <GrpHdr><MsgId>MSG-{window}</MsgId><CreDtTm>{window}T23:00:00Z</CreDtTm></GrpHdr>
    <Ntfctn>
      <Id>NTF-{window}</Id>
      <Acct><Id><IBAN>US00BANK00000000000001</IBAN></Id></Acct>
{chr(10).join(entries)}
    </Ntfctn>
  </BkToCstmrDbtCdtNtfctn>
</Document>
"""


def reconcile(
    *,
    state: Path,
    window: str,
    fees: Path,
    statement: Path,
    out: Path,
) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "reconcile",
        "--state",
        state,
        "--window",
        window,
        "--statement",
        statement,
        "--fees",
        fees,
        "--out",
        out,
    )


def seal(*, state: Path, window: str, fees: Path) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "seal", "--state", state, "--window", window, "--fees", fees
    )


def verify(
    *, state: Path, window: str, fees: Path, out: Path
) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "verify",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--out",
        out,
    )


def recover(*, state: Path) -> subprocess.CompletedProcess[str]:
    return run_cli("recover", "--state", state)


def run_gateway(
    *args: object, env: dict[str, str] | None = None, timeout: int = 60
) -> subprocess.CompletedProcess[str]:
    child_env = os.environ.copy()
    child_env["PYTHONPATH"] = str(GATEWAY_ROOT)
    if env:
        child_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "settlement_gateway", *map(str, args)],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=child_env,
    )


def dispatch_window(
    *, state: Path, window: str, fees: Path, spool: Path
) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "dispatch",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--spool",
        spool,
    )


def gateway_verify_window(
    *,
    state: Path,
    window: str,
    fees: Path,
    spool: Path,
    gateway_db: Path,
) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "gateway-verify",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--spool",
        spool,
        "--gateway-db",
        gateway_db,
    )


def migrate_state(
    *, legacy_state: Path, state: Path
) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "migrate",
        "--legacy-state",
        legacy_state,
        "--state",
        state,
    )


def one_usd_window(
    tmp_path: Path, window: str, *, gross: str = "100.00", tid: str = "T1"
) -> tuple[Path, Path, Path]:
    fees = fees_file(tmp_path / "fees.yaml")
    transfers_path, positions_path = batch(
        tmp_path / "data",
        "data",
        [transfer(window, tid, 1, gross)],
        positions(window, tid, 1, gross),
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0
    out = tmp_path / "out"
    assert close(tmp_path, state, window, fees, out).returncode == 0
    return fees, state, out


def sealed_window(
    tmp_path: Path, window: str, *, gross: str = "100.00", tid: str = "T1"
) -> tuple[Path, Path, Path]:
    fees, state, out = one_usd_window(tmp_path, window, gross=gross, tid=tid)
    statement = statement_from_out(tmp_path, out)
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    assert seal(state=state, window=window, fees=fees).returncode == 0
    return fees, state, out


def zero_fee_window(
    tmp_path: Path, window: str = "2026-06-01"
) -> tuple[Path, Path, Path]:
    fees = fees_file(
        tmp_path / "fees.yaml", usd_rate=0, usd_fixed=0, usd_max=None
    )
    transfers_path, positions_path = batch(
        tmp_path / "data",
        "data",
        [transfer(window, "T1", 1, "100.00")],
        positions(window, "T1", 1, "100.00"),
    )
    state = tmp_path / "state"
    out = tmp_path / "out"
    assert ingest(
        tmp_path, state, window, transfers_path, positions_path, fees
    ).returncode == 0
    assert close(tmp_path, state, window, fees, out).returncode == 0
    statement = statement_from_out(tmp_path, out)
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    assert seal(state=state, window=window, fees=fees).returncode == 0
    return fees, state, out


def mojaloop_check_window(
    *, state: Path, window: str, fees: Path, snapshot: Path, out: Path
) -> subprocess.CompletedProcess[str]:
    return run_cli(
        "mojaloop-check",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--snapshot",
        snapshot,
        "--out",
        out,
    )


def statement_from_out(tmp_path: Path, out: Path) -> Path:
    positions_payload = read_json(out / "positions.json")
    statement = tmp_path / "bank.xml"
    statement.write_text(
        bank_xml(
            positions_payload["window"],
            bank_records_from_positions(
                positions_payload["window"], positions_payload["positions"]
            ),
        ),
        encoding="utf-8",
    )
    return statement


def test_reconcile_then_seal_full_lifecycle(tmp_path: Path) -> None:
    window = "2026-04-01"
    fees, state, out = one_usd_window(tmp_path, window)
    statement = statement_from_out(tmp_path, out)
    result = reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    )
    assert result.returncode == 0, result.stderr
    doc = read_json(out / "reconciliation.json")
    assert doc["matched"] is True
    assert len(doc["matches"]) == 3
    assert doc["breaks"] == []
    assert not any(doc["excluded"].values())
    assert doc["ledger_run_id"] == read_json(out / "manifest.json")["run_id"]
    assert seal(state=state, window=window, fees=fees).returncode == 0
    assert verify(state=state, window=window, fees=fees, out=out).returncode == 0


def test_reconcile_missing_bank_entry_blocks_seal_until_fixed(tmp_path: Path) -> None:
    window = "2026-04-02"
    fees, state, out = one_usd_window(tmp_path, window)
    positions_payload = read_json(out / "positions.json")
    records = bank_records_from_positions(window, positions_payload["positions"])
    partial = [item for item in records if "PAYER-A" not in item["reference"]]
    statement = tmp_path / "partial.xml"
    statement.write_text(bank_xml(window, partial), encoding="utf-8")
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    assert read_json(out / "reconciliation.json")["matched"] is False
    assert seal(state=state, window=window, fees=fees).returncode != 0

    full = tmp_path / "full.xml"
    full.write_text(bank_xml(window, records), encoding="utf-8")
    assert reconcile(
        state=state, window=window, fees=fees, statement=full, out=out
    ).returncode == 0
    assert read_json(out / "reconciliation.json")["matched"] is True
    assert seal(state=state, window=window, fees=fees).returncode == 0


def test_reconcile_extra_bank_entry_is_a_break(tmp_path: Path) -> None:
    window = "2026-04-03"
    fees, state, out = one_usd_window(tmp_path, window)
    positions_payload = read_json(out / "positions.json")
    records = bank_records_from_positions(window, positions_payload["positions"])
    records.append(
        {
            "currency": "USD",
            "amount_minor": 500,
            "reference": f"SETTLE-{window}-UNKNOWN",
            "value_date": window,
            "status": "BOOK",
        }
    )
    statement = tmp_path / "extra.xml"
    statement.write_text(bank_xml(window, records), encoding="utf-8")
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    doc = read_json(out / "reconciliation.json")
    assert doc["matched"] is False
    assert any(item["record_id"].startswith("bank:") for item in doc["breaks"])
    assert seal(state=state, window=window, fees=fees).returncode != 0


def test_reconcile_pending_bank_entry_is_not_silently_ignored(tmp_path: Path) -> None:
    window = "2026-04-04"
    fees, state, out = one_usd_window(tmp_path, window)
    positions_payload = read_json(out / "positions.json")
    records = bank_records_from_positions(window, positions_payload["positions"])
    records[0]["status"] = "PDNG"
    statement = tmp_path / "pending.xml"
    statement.write_text(bank_xml(window, records), encoding="utf-8")
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    doc = read_json(out / "reconciliation.json")
    assert doc["matched"] is False
    assert doc["excluded"].get("bank") or any(
        item["record_id"].startswith("bank:") for item in doc["breaks"]
    )
    assert seal(state=state, window=window, fees=fees).returncode != 0


def test_reconcile_is_idempotent(tmp_path: Path) -> None:
    window = "2026-04-05"
    fees, state, out = one_usd_window(tmp_path, window)
    statement = statement_from_out(tmp_path, out)
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    first = (out / "reconciliation.json").read_bytes()
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    assert (out / "reconciliation.json").read_bytes() == first
    assert len(read_json(out / "reconciliation.json")["matches"]) == 3


def test_reconcile_rejects_malformed_statement_atomically(tmp_path: Path) -> None:
    window = "2026-04-06"
    fees, state, out = one_usd_window(tmp_path, window)
    statement = tmp_path / "bad.xml"
    statement.write_text("<Document><BkToCstmrDbtCdtNtfctn>", encoding="utf-8")
    before = tree_digest(state)
    result = reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    )
    assert result.returncode != 0
    assert tree_digest(state) == before
    assert not (out / "reconciliation.json").exists()


def test_reconcile_rejects_open_and_sealed_windows(tmp_path: Path) -> None:
    window = "2026-04-07"
    fees = fees_file(tmp_path / "fees.yaml")
    transfers_path, positions_path = batch(
        tmp_path / "data",
        "data",
        [transfer(window, "T1", 1, "100.00")],
        positions(window, "T1", 1, "100.00"),
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0
    dummy = tmp_path / "dummy.xml"
    dummy.write_text(bank_xml(window, []), encoding="utf-8")
    assert reconcile(
        state=state, window=window, fees=fees, statement=dummy, out=tmp_path / "out"
    ).returncode != 0
    assert close(tmp_path, state, window, fees, tmp_path / "out").returncode == 0
    statement = statement_from_out(tmp_path, tmp_path / "out")
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=tmp_path / "out"
    ).returncode == 0
    assert seal(state=state, window=window, fees=fees).returncode == 0
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=tmp_path / "out"
    ).returncode != 0


def test_seal_requires_matched_reconciliation_and_is_idempotent(tmp_path: Path) -> None:
    window = "2026-04-08"
    fees, state, out = one_usd_window(tmp_path, window)
    assert seal(state=state, window=window, fees=fees).returncode != 0
    statement = statement_from_out(tmp_path, out)
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    assert seal(state=state, window=window, fees=fees).returncode == 0
    assert seal(state=state, window=window, fees=fees).returncode == 0


def test_verify_detects_tampered_outputs_without_mutating_state(tmp_path: Path) -> None:
    window = "2026-04-09"
    fees, state, out = one_usd_window(tmp_path, window)
    statement = statement_from_out(tmp_path, out)
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    assert seal(state=state, window=window, fees=fees).returncode == 0
    before = tree_digest(state)
    assert verify(state=state, window=window, fees=fees, out=out).returncode == 0
    assert tree_digest(state) == before

    positions_path = out / "positions.json"
    original = positions_path.read_bytes()
    payload = json.loads(original)
    payload["positions"][0]["net_minor"] += 1
    positions_path.write_text(json.dumps(payload), encoding="utf-8")
    assert verify(state=state, window=window, fees=fees, out=out).returncode != 0
    positions_path.write_bytes(original)
    assert verify(state=state, window=window, fees=fees, out=out).returncode == 0


def test_verify_requires_matching_reconciliation_file(tmp_path: Path) -> None:
    window = "2026-04-10"
    fees, state, out = one_usd_window(tmp_path, window)
    statement = statement_from_out(tmp_path, out)
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    assert seal(state=state, window=window, fees=fees).returncode == 0
    recon_path = out / "reconciliation.json"
    original = recon_path.read_bytes()
    payload = json.loads(original)
    payload["matched"] = False
    recon_path.write_text(json.dumps(payload), encoding="utf-8")
    assert verify(state=state, window=window, fees=fees, out=out).returncode != 0
    recon_path.unlink()
    assert verify(state=state, window=window, fees=fees, out=out).returncode != 0
    recon_path.write_bytes(original)
    assert verify(state=state, window=window, fees=fees, out=out).returncode == 0


def test_late_correction_after_seal_goes_to_next_window(tmp_path: Path) -> None:
    w1 = "2026-04-11"
    w2 = "2026-04-12"
    fees, state, out1 = one_usd_window(tmp_path, w1)
    statement = statement_from_out(tmp_path, out1)
    assert reconcile(
        state=state, window=w1, fees=fees, statement=statement, out=out1
    ).returncode == 0
    assert seal(state=state, window=w1, fees=fees).returncode == 0
    extra = batch(
        tmp_path / "extra",
        "extra",
        [transfer(w1, "T2", 1, "50.00")],
        positions(w1, "T2", 1, "50.00"),
    )
    assert ingest(tmp_path, state, w1, extra[0], extra[1], fees).returncode != 0

    correction = batch(
        tmp_path / "correction",
        "correction",
        [transfer(w2, "T1", 2, "120.00")],
        positions(w2, "T1", 2, "120.00"),
    )
    assert ingest(tmp_path, state, w2, correction[0], correction[1], fees).returncode == 0
    out2 = tmp_path / "out2"
    assert close(tmp_path, state, w2, fees, out2).returncode == 0
    entry = read_json(out2 / "ledger.json")["entries"][0]
    assert entry["prior_revision"] == 1
    assert entry["transfer_id"] == "T1"


def test_verify_detects_ambiguous_bank_entries(tmp_path: Path) -> None:
    window = "2026-04-13"
    fees, state, out = one_usd_window(tmp_path, window)
    positions_payload = read_json(out / "positions.json")
    records = bank_records_from_positions(window, positions_payload["positions"])
    records.append(dict(records[0]))
    statement = tmp_path / "ambiguous.xml"
    statement.write_text(bank_xml(window, records), encoding="utf-8")
    assert reconcile(
        state=state, window=window, fees=fees, statement=statement, out=out
    ).returncode == 0
    doc = read_json(out / "reconciliation.json")
    assert doc["matched"] is False
    assert any(item["reason"] == "ambiguous" for item in doc["breaks"])
    assert seal(state=state, window=window, fees=fees).returncode != 0


def test_close_failpoint_after_output_is_recoverable(tmp_path: Path) -> None:
    window = "2026-04-14"
    fees = fees_file(tmp_path / "fees.yaml")
    transfers_path, positions_path = batch(
        tmp_path / "data",
        "data",
        [transfer(window, "T1", 1, "100.00")],
        positions(window, "T1", 1, "100.00"),
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0
    out = tmp_path / "out"
    failed = run_cli(
        "close",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--out",
        out,
        env={"CLEARING_FAILPOINT": "close_after_output"},
    )
    assert failed.returncode == 77
    assert (out / "manifest.json").exists()
    recovered = recover(state=state)
    assert recovered.returncode == 0
    assert window in json.loads(recovered.stdout)["cleared_pending"]
    assert close(tmp_path, state, window, fees, out).returncode == 0
    assert verify(state=state, window=window, fees=fees, out=out).returncode == 0


def test_close_failpoint_after_state_is_recoverable(tmp_path: Path) -> None:
    window = "2026-04-15"
    fees = fees_file(tmp_path / "fees.yaml")
    transfers_path, positions_path = batch(
        tmp_path / "data",
        "data",
        [transfer(window, "T1", 1, "100.00")],
        positions(window, "T1", 1, "100.00"),
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0
    out = tmp_path / "out"
    failed = run_cli(
        "close",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--out",
        out,
        env={"CLEARING_FAILPOINT": "close_after_state"},
    )
    assert failed.returncode == 77
    recovered = recover(state=state)
    assert recovered.returncode == 0
    assert verify(state=state, window=window, fees=fees, out=out).returncode == 0
    assert close(tmp_path, state, window, fees, out).returncode == 0


def test_cutoff_boundary(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml", cutoff="17:00:00")
    window = "2026-03-02"
    accepted = batch(
        tmp_path / "accepted",
        "ok",
        [transfer(window, "T-OK", 1, "100.00", occurred=f"{window}T17:00:00Z")],
        positions(window, "T-OK", 1, "100.00"),
    )
    state = tmp_path / "state-ok"
    result = ingest(tmp_path, state, window, accepted[0], accepted[1], fees)
    assert result.returncode == 0, result.stderr
    out = tmp_path / "out-ok"
    result = close(tmp_path, state, window, fees, out)
    assert result.returncode == 0, result.stderr

    late = batch(
        tmp_path / "late",
        "late",
        [transfer(window, "T-LATE", 1, "100.00", occurred=f"{window}T17:00:00.000001Z")],
        positions(window, "T-LATE", 1, "100.00"),
    )
    rejected_state = tmp_path / "state-late"
    result = ingest(tmp_path, rejected_state, window, late[0], late[1], fees)
    assert result.returncode != 0
    assert not (rejected_state / "state.json").exists()


def test_conflicting_revision_is_rejected_atomically(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-03"
    first = batch(
        tmp_path / "first",
        "first",
        [transfer(window, "T1", 1, "100.00")],
        positions(window, "T1", 1, "100.00"),
    )
    state = tmp_path / "state"
    result = ingest(tmp_path, state, window, first[0], first[1], fees)
    assert result.returncode == 0, result.stderr
    before = tree_digest(state)

    second = batch(
        tmp_path / "second",
        "second",
        [transfer(window, "T1", 1, "120.00")],
        positions(window, "T1", 1, "120.00"),
    )
    result = ingest(tmp_path, state, window, second[0], second[1], fees)
    assert result.returncode != 0
    assert tree_digest(state) == before
    out = tmp_path / "out"
    result = close(tmp_path, state, window, fees, out)
    assert result.returncode == 0, result.stderr
    entry = read_json(out / "ledger.json")["entries"][0]
    assert entry["target_gross_minor"] == 10000


def test_missing_position_blocks_close_and_retry_succeeds(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-04"
    transfers_path = write_csv(
        tmp_path / "t.csv",
        HEADER_TRANSFERS,
        [transfer(window, "T1", 1, "100.00")],
    )
    incomplete = positions(window, "T1", 1, "100.00")[:1]
    positions_path = write_csv(tmp_path / "p.csv", HEADER_POSITIONS, incomplete)
    state = tmp_path / "state"
    result = ingest(tmp_path, state, window, transfers_path, positions_path, fees)
    assert result.returncode == 0, result.stderr
    out = tmp_path / "out"
    result = close(tmp_path, state, window, fees, out)
    assert result.returncode != 0
    assert not out.exists()

    complete = positions(window, "T1", 1, "100.00")
    positions_fixed = write_csv(tmp_path / "p2.csv", HEADER_POSITIONS, complete)
    result = ingest(tmp_path, state, window, transfers_path, positions_fixed, fees)
    assert result.returncode == 0, result.stderr
    result = close(tmp_path, state, window, fees, out)
    assert result.returncode == 0, result.stderr
    assert read_json(out / "manifest.json")["counts"]["settled_transfers"] == 1


def test_orphan_position_is_reported_as_break(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-05"
    rows = positions(window, "T1", 1, "100.00") + [
        {
            "window": window,
            "transfer_id": "T-ORPHAN",
            "revision": 1,
            "currency": "USD",
            "role": "PAYER",
            "participant": "X",
            "amount": "-10.00",
        }
    ]
    transfers_path, positions_path = batch(
        tmp_path / "data", "data", [transfer(window, "T1", 1, "100.00")], rows
    )
    state = tmp_path / "state"
    result = ingest(tmp_path, state, window, transfers_path, positions_path, fees)
    assert result.returncode == 0, result.stderr
    out = tmp_path / "out"
    result = close(tmp_path, state, window, fees, out)
    assert result.returncode == 0, result.stderr
    breaks = read_json(out / "breaks.json")
    assert len(breaks) == 1
    assert breaks[0]["reason"] == "ORPHAN_POSITION"
    assert breaks[0]["transfer_id"] == "T-ORPHAN"


def test_fee_rounding_is_half_even(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml", usd_rate=250, usd_fixed=30)
    window = "2026-03-06"
    transfers_path, positions_path = batch(
        tmp_path / "data", "data", [transfer(window, "T1", 1, "1.00")], positions(window, "T1", 1, "1.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0
    out = tmp_path / "out"
    assert close(tmp_path, state, window, fees, out).returncode == 0
    entry = read_json(out / "ledger.json")["entries"][0]
    assert entry["target_fee_minor"] == 32
    postings = {item["role"]: item["amount_minor"] for item in entry["postings"]}
    assert postings == {"PAYER": -100, "PAYEE": 68, "FEE": 32}


def test_shuffled_rows_produce_identical_core_outputs(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-07"
    transfers = [
        transfer(window, "T1", 1, "100.00"),
        transfer(window, "T2", 1, "250.00"),
    ]
    pos = positions(window, "T1", 1, "100.00") + positions(window, "T2", 1, "250.00")

    def run(label: str, t_rows: list[dict[str, Any]], p_rows: list[dict[str, Any]]) -> Path:
        t_path, p_path = batch(tmp_path / label, label, t_rows, p_rows)
        state = tmp_path / f"state-{label}"
        assert ingest(tmp_path, state, window, t_path, p_path, fees).returncode == 0
        out = tmp_path / f"out-{label}"
        assert close(tmp_path, state, window, fees, out).returncode == 0
        return out

    first = run("a", transfers, pos)
    second = run("b", list(reversed(transfers)), list(reversed(pos)))
    assert core_digest(first) == core_digest(second)
    assert read_json(first / "manifest.json")["run_id"] == read_json(second / "manifest.json")["run_id"]


def test_closed_window_rejects_new_transfer(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-08"
    first = batch(
        tmp_path / "first", "first", [transfer(window, "T1", 1, "100.00")], positions(window, "T1", 1, "100.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, first[0], first[1], fees).returncode == 0
    out = tmp_path / "out"
    assert close(tmp_path, state, window, fees, out).returncode == 0
    before = tree_digest(state)
    second = batch(
        tmp_path / "second",
        "second",
        [transfer(window, "T2", 1, "50.00")],
        positions(window, "T2", 1, "50.00"),
    )
    result = ingest(tmp_path, state, window, second[0], second[1], fees)
    assert result.returncode != 0
    assert tree_digest(state) == before


def test_correction_in_next_window_uses_delta(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    w1 = "2026-03-09"
    w2 = "2026-03-10"
    first = batch(
        tmp_path / "w1", "w1", [transfer(w1, "T1", 1, "100.00")], positions(w1, "T1", 1, "100.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, w1, first[0], first[1], fees).returncode == 0
    out1 = tmp_path / "out1"
    assert close(tmp_path, state, w1, fees, out1).returncode == 0
    before = core_digest(out1)

    second = batch(
        tmp_path / "w2", "w2", [transfer(w2, "T1", 2, "120.00")], positions(w2, "T1", 2, "120.00")
    )
    assert ingest(tmp_path, state, w2, second[0], second[1], fees).returncode == 0
    out2 = tmp_path / "out2"
    assert close(tmp_path, state, w2, fees, out2).returncode == 0
    entry = read_json(out2 / "ledger.json")["entries"][0]
    assert entry["prior_revision"] == 1
    postings = {item["role"]: item["amount_minor"] for item in entry["postings"]}
    assert postings == {"PAYER": -2000, "PAYEE": 1950, "FEE": 50}
    manifest = read_json(out2 / "manifest.json")
    assert manifest["prior_windows"] == [w1]
    assert core_digest(out1) == before


def test_cancellation_reverses_previous_settlement(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    w1 = "2026-03-11"
    w2 = "2026-03-12"
    first = batch(
        tmp_path / "w1", "w1", [transfer(w1, "T1", 1, "100.00")], positions(w1, "T1", 1, "100.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, w1, first[0], first[1], fees).returncode == 0
    out1 = tmp_path / "out1"
    assert close(tmp_path, state, w1, fees, out1).returncode == 0

    second = batch(
        tmp_path / "w2", "w2", [transfer(w2, "T1", 2, "0.00")], positions(w2, "T1", 2, "0.00")
    )
    assert ingest(tmp_path, state, w2, second[0], second[1], fees).returncode == 0
    out2 = tmp_path / "out2"
    assert close(tmp_path, state, w2, fees, out2).returncode == 0
    entry = read_json(out2 / "ledger.json")["entries"][0]
    assert entry["target_gross_minor"] == 0
    postings = {item["role"]: item["amount_minor"] for item in entry["postings"]}
    assert postings == {"PAYER": 10000, "PAYEE": -9720, "FEE": -280}


def test_latest_revision_wins_and_stale_rows_break(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-13"
    rev2 = batch(
        tmp_path / "rev2", "rev2", [transfer(window, "T1", 2, "120.00")], positions(window, "T1", 2, "120.00")
    )
    rev1 = batch(
        tmp_path / "rev1", "rev1", [transfer(window, "T1", 1, "100.00")], positions(window, "T1", 1, "100.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, rev2[0], rev2[1], fees).returncode == 0
    assert ingest(tmp_path, state, window, rev1[0], rev1[1], fees).returncode == 0
    out = tmp_path / "out"
    assert close(tmp_path, state, window, fees, out).returncode == 0
    ledger = read_json(out / "ledger.json")["entries"]
    assert len(ledger) == 1
    assert ledger[0]["revision"] == 2
    breaks = read_json(out / "breaks.json")
    assert len(breaks) == 3
    reasons = sorted(item["reason"] for item in breaks)
    assert reasons == ["ORPHAN_POSITION", "ORPHAN_POSITION", "STALE_REVISION"]


def test_duplicate_position_conflict_is_rejected(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-14"
    rows = positions(window, "T1", 1, "100.00")
    rows.append(
        {
            "window": window,
            "transfer_id": "T1",
            "revision": 1,
            "currency": "USD",
            "role": "PAYER",
            "participant": "PAYER-A",
            "amount": "-99.00",
        }
    )
    transfers_path, positions_path = batch(
        tmp_path / "data", "data", [transfer(window, "T1", 1, "100.00")], rows
    )
    state = tmp_path / "state"
    result = ingest(tmp_path, state, window, transfers_path, positions_path, fees)
    assert result.returncode != 0
    assert not (state / "state.json").exists()


def test_fee_schedule_digest_must_match_at_close(tmp_path: Path) -> None:
    fees_a = fees_file(tmp_path / "fees-a.yaml", usd_rate=250)
    fees_b = fees_file(tmp_path / "fees-b.yaml", usd_rate=100)
    window = "2026-03-15"
    transfers_path, positions_path = batch(
        tmp_path / "data", "data", [transfer(window, "T1", 1, "100.00")], positions(window, "T1", 1, "100.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees_a).returncode == 0
    out = tmp_path / "out"
    result = close(tmp_path, state, window, fees_b, out)
    assert result.returncode != 0
    assert not out.exists()


def test_earlier_open_window_must_close_first(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    w1 = "2026-03-16"
    w2 = "2026-03-17"
    first = batch(
        tmp_path / "w1", "w1", [transfer(w1, "T1", 1, "100.00")], positions(w1, "T1", 1, "100.00")
    )
    second = batch(
        tmp_path / "w2", "w2", [transfer(w2, "T2", 1, "50.00")], positions(w2, "T2", 1, "50.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, w1, first[0], first[1], fees).returncode == 0
    assert ingest(tmp_path, state, w2, second[0], second[1], fees).returncode == 0
    out = tmp_path / "out"
    result = close(tmp_path, state, w2, fees, out)
    assert result.returncode != 0
    assert not out.exists()


def test_later_closed_window_blocks_earlier_close(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    w1 = "2026-03-22"
    w2 = "2026-03-23"
    later = batch(
        tmp_path / "w2", "w2", [transfer(w2, "T2", 1, "50.00")], positions(w2, "T2", 1, "50.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, w2, later[0], later[1], fees).returncode == 0
    out2 = tmp_path / "out2"
    assert close(tmp_path, state, w2, fees, out2).returncode == 0

    earlier = batch(
        tmp_path / "w1", "w1", [transfer(w1, "T1", 1, "100.00")], positions(w1, "T1", 1, "100.00")
    )
    assert ingest(tmp_path, state, w1, earlier[0], earlier[1], fees).returncode == 0
    out1 = tmp_path / "out1"
    result = close(tmp_path, state, w1, fees, out1)
    assert result.returncode != 0
    assert not out1.exists()


def test_reingest_and_reclose_are_idempotent(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-18"
    transfers_path, positions_path = batch(
        tmp_path / "data", "data", [transfer(window, "T1", 1, "100.00")], positions(window, "T1", 1, "100.00")
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0
    out = tmp_path / "out"
    assert close(tmp_path, state, window, fees, out).returncode == 0
    first = core_digest(out)
    assert close(tmp_path, state, window, fees, out).returncode == 0
    assert core_digest(out) == first


def test_duplicate_rows_in_a_new_file_are_idempotent(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-21"
    transfers_path, positions_path = batch(
        tmp_path / "first",
        "first",
        [transfer(window, "T1", 1, "100.00")],
        positions(window, "T1", 1, "100.00"),
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0

    # Different file bytes (position rows reversed), same natural keys.
    positions_again = list(reversed(positions(window, "T1", 1, "100.00")))
    transfers_again, positions_again_path = batch(
        tmp_path / "second",
        "second",
        [transfer(window, "T1", 1, "100.00")],
        positions_again,
    )
    result = ingest(tmp_path, state, window, transfers_again, positions_again_path, fees)
    assert result.returncode == 0, result.stderr
    out = tmp_path / "out"
    assert close(tmp_path, state, window, fees, out).returncode == 0
    assert read_json(out / "manifest.json")["counts"]["settled_transfers"] == 1


def test_jpy_uses_zero_decimal_minor_units(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml", jpy_rate=100)
    window = "2026-03-19"
    transfers_path, positions_path = batch(
        tmp_path / "data",
        "data",
        [transfer(window, "J1", 1, "105", currency="JPY")],
        positions(window, "J1", 1, "105", currency="JPY"),
    )
    state = tmp_path / "state"
    assert ingest(tmp_path, state, window, transfers_path, positions_path, fees).returncode == 0
    out = tmp_path / "out"
    assert close(tmp_path, state, window, fees, out).returncode == 0
    entry = read_json(out / "ledger.json")["entries"][0]
    assert entry["target_gross_minor"] == 105
    assert entry["target_fee_minor"] == 1
    positions_payload = read_json(out / "positions.json")
    assert positions_payload["currency_totals"] == [{"currency": "JPY", "net_minor": 0}]


def test_dispatch_requires_a_sealed_window(tmp_path: Path) -> None:
    window = "2026-05-01"
    fees, state, _out = one_usd_window(tmp_path, window)
    spool = tmp_path / "spool"
    result = dispatch_window(state=state, window=window, fees=fees, spool=spool)
    assert result.returncode != 0
    assert list((spool / "outbox").glob("*.json")) == []


def test_dispatch_and_gateway_apply_a_sealed_window(tmp_path: Path) -> None:
    window = "2026-05-02"
    fees, state, _out = sealed_window(tmp_path, window)
    spool = tmp_path / "spool"
    db = tmp_path / "gateway.db"
    assert dispatch_window(state=state, window=window, fees=fees, spool=spool).returncode == 0
    instructions = list((spool / "outbox").glob("*.json"))
    assert len(instructions) == 1
    instruction = json.loads(instructions[0].read_text(encoding="utf-8"))
    assert instruction["protocol"] == "settlement-gateway-v1"
    assert len(instruction["postings"]) == 3
    assert run_gateway("init", "--db", db).returncode == 0
    assert run_gateway("run", "--db", db, "--spool", spool, "--once").returncode == 0
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode == 0
    exported = json.loads(run_gateway("export", "--db", db).stdout)
    balances = {
        (item["currency"], item["participant"]): item["net_minor"]
        for item in exported["accounts"]
    }
    assert balances[("USD", "PAYER-A")] == -10000
    assert balances[("USD", "PAYEE-B")] == 9720
    assert balances[("USD", "CLEARING_FEES")] == 280


def test_dispatch_is_idempotent(tmp_path: Path) -> None:
    window = "2026-05-03"
    fees, state, _out = sealed_window(tmp_path, window)
    spool = tmp_path / "spool"
    db = tmp_path / "gateway.db"
    assert dispatch_window(state=state, window=window, fees=fees, spool=spool).returncode == 0
    assert dispatch_window(state=state, window=window, fees=fees, spool=spool).returncode == 0
    assert len(list((spool / "outbox").glob("*.json"))) == 1
    assert run_gateway("init", "--db", db).returncode == 0
    assert run_gateway("run", "--db", db, "--spool", spool, "--once").returncode == 0
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode == 0
    exported = json.loads(run_gateway("export", "--db", db).stdout)
    balances = {
        (item["currency"], item["participant"]): item["net_minor"]
        for item in exported["accounts"]
    }
    assert balances[("USD", "PAYEE-B")] == 9720


def test_gateway_crash_after_ledger_before_ack_is_idempotent(tmp_path: Path) -> None:
    window = "2026-05-04"
    fees, state, _out = sealed_window(tmp_path, window)
    spool = tmp_path / "spool"
    db = tmp_path / "gateway.db"
    assert dispatch_window(state=state, window=window, fees=fees, spool=spool).returncode == 0
    assert run_gateway("init", "--db", db).returncode == 0
    failed = run_gateway(
        "run", "--db", db, "--spool", spool, "--once",
        env={"GATEWAY_FAILPOINT": "after_ledger_before_ack"},
    )
    assert failed.returncode == 77
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode != 0
    assert run_gateway("run", "--db", db, "--spool", spool, "--once").returncode == 0
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode == 0
    exported = json.loads(run_gateway("export", "--db", db).stdout)
    balances = {
        (item["currency"], item["participant"]): item["net_minor"]
        for item in exported["accounts"]
    }
    assert balances[("USD", "PAYEE-B")] == 9720


def test_gateway_crash_after_ack_before_cleanup_is_idempotent(tmp_path: Path) -> None:
    window = "2026-05-05"
    fees, state, _out = sealed_window(tmp_path, window)
    spool = tmp_path / "spool"
    db = tmp_path / "gateway.db"
    assert dispatch_window(state=state, window=window, fees=fees, spool=spool).returncode == 0
    assert run_gateway("init", "--db", db).returncode == 0
    failed = run_gateway(
        "run", "--db", db, "--spool", spool, "--once",
        env={"GATEWAY_FAILPOINT": "after_ack_before_cleanup"},
    )
    assert failed.returncode == 77
    assert list((spool / "acks").glob("*.json"))
    assert list((spool / "outbox").glob("*.json"))
    assert run_gateway("run", "--db", db, "--spool", spool, "--once").returncode == 0
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode == 0
    exported = json.loads(run_gateway("export", "--db", db).stdout)
    balances = {
        (item["currency"], item["participant"]): item["net_minor"]
        for item in exported["accounts"]
    }
    assert balances[("USD", "PAYEE-B")] == 9720


def test_gateway_verify_detects_tampered_ledger(tmp_path: Path) -> None:
    window = "2026-05-06"
    fees, state, _out = sealed_window(tmp_path, window)
    spool = tmp_path / "spool"
    db = tmp_path / "gateway.db"
    assert dispatch_window(state=state, window=window, fees=fees, spool=spool).returncode == 0
    assert run_gateway("init", "--db", db).returncode == 0
    assert run_gateway("run", "--db", db, "--spool", spool, "--once").returncode == 0
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode == 0
    connection = sqlite3.connect(db)
    try:
        connection.execute(
            "UPDATE accounts SET net_minor = net_minor + 1 WHERE participant = 'PAYEE-B'"
        )
        connection.commit()
    finally:
        connection.close()
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode != 0


def test_gateway_verify_detects_tampered_ack(tmp_path: Path) -> None:
    window = "2026-05-07"
    fees, state, _out = sealed_window(tmp_path, window)
    spool = tmp_path / "spool"
    db = tmp_path / "gateway.db"
    assert dispatch_window(state=state, window=window, fees=fees, spool=spool).returncode == 0
    assert run_gateway("init", "--db", db).returncode == 0
    assert run_gateway("run", "--db", db, "--spool", spool, "--once").returncode == 0
    ack_path = next((spool / "acks").glob("*.json"))
    ack = json.loads(ack_path.read_text(encoding="utf-8"))
    ack["status"] = "REJECTED"
    ack_path.write_text(json.dumps(ack), encoding="utf-8")
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode != 0


def test_gateway_verify_requires_dispatch(tmp_path: Path) -> None:
    window = "2026-05-08"
    fees, state, _out = sealed_window(tmp_path, window)
    spool = tmp_path / "spool"
    db = tmp_path / "gateway.db"
    assert run_gateway("init", "--db", db).returncode == 0
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode != 0


def test_recover_clears_pending_dispatch(tmp_path: Path) -> None:
    window = "2026-05-09"
    fees, state, _out = sealed_window(tmp_path, window)
    spool = tmp_path / "spool"
    db = tmp_path / "gateway.db"
    failed = run_cli(
        "dispatch",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--spool",
        spool,
        env={"CLEARING_FAILPOINT": "dispatch_after_outbox"},
    )
    assert failed.returncode == 77
    assert list((spool / "outbox").glob("*.json"))
    assert recover(state=state).returncode == 0
    assert dispatch_window(state=state, window=window, fees=fees, spool=spool).returncode == 0
    assert run_gateway("init", "--db", db).returncode == 0
    assert run_gateway("run", "--db", db, "--spool", spool, "--once").returncode == 0
    assert gateway_verify_window(
        state=state, window=window, fees=fees, spool=spool, gateway_db=db
    ).returncode == 0


def test_gateway_source_is_immutable() -> None:
    app_dir = Path(settlement_gateway.__file__).resolve().parent
    original = GATEWAY_ROOT / "settlement_gateway"
    app_files = {p.name: p.read_bytes() for p in app_dir.glob("*.py")}
    original_files = {p.name: p.read_bytes() for p in original.glob("*.py")}
    assert app_files == original_files


def test_migrate_v2_state_then_close_and_verify(tmp_path: Path) -> None:
    state = tmp_path / "state"
    out = tmp_path / "out"
    window = "2026-04-01"
    assert migrate_state(legacy_state=LEGACY_STATE, state=state).returncode == 0
    assert migrate_state(legacy_state=LEGACY_STATE, state=state).returncode == 0
    assert close(tmp_path, state, window, LEGACY_FEES, out).returncode == 0
    assert verify(state=state, window=window, fees=LEGACY_FEES, out=out).returncode == 0


def test_migrate_failpoint_after_state_is_recoverable(tmp_path: Path) -> None:
    state = tmp_path / "state"
    out = tmp_path / "out"
    window = "2026-04-01"
    failed = run_cli(
        "migrate",
        "--legacy-state",
        LEGACY_STATE,
        "--state",
        state,
        env={"CLEARING_FAILPOINT": "migrate_after_state"},
    )
    assert failed.returncode == 77
    assert recover(state=state).returncode == 0
    assert migrate_state(legacy_state=LEGACY_STATE, state=state).returncode == 0
    assert close(tmp_path, state, window, LEGACY_FEES, out).returncode == 0
    assert verify(state=state, window=window, fees=LEGACY_FEES, out=out).returncode == 0


def test_migrate_rejects_a_conflicting_legacy_source(tmp_path: Path) -> None:
    state = tmp_path / "state"
    assert migrate_state(legacy_state=LEGACY_STATE, state=state).returncode == 0
    changed = json.loads(LEGACY_STATE.read_text(encoding="utf-8"))
    changed["windows"]["2026-04-01"]["run_id"] = "0" * 64
    second = tmp_path / "second-legacy.json"
    second.write_text(json.dumps(changed), encoding="utf-8")
    assert migrate_state(legacy_state=second, state=state).returncode != 0


def test_randomized_end_to_end_reconciliation_and_gateway(tmp_path: Path) -> None:
    for index in range(3):
        case = tmp_path / f"random-{index}"
        case.mkdir(parents=True, exist_ok=True)
        window = f"2026-{secrets.choice([7, 8, 9]):02d}-{1 + secrets.randbelow(28):02d}"
        currency = secrets.choice(["USD", "JPY"])
        gross_minor = 100 + secrets.randbelow(499900)
        gross = format_amount(gross_minor, currency)
        tid = "R" + secrets.token_hex(4).upper()
        payer = "PAYER-" + secrets.token_hex(3).upper()
        payee = "PAYEE-" + secrets.token_hex(3).upper()
        fees = fees_file(case / "fees.yaml")
        transfers_path, positions_path = batch(
            case / "data",
            "data",
            [transfer(window, tid, 1, gross, currency=currency, payer=payer, payee=payee)],
            positions(
                window, tid, 1, gross, currency=currency, payer=payer, payee=payee
            ),
        )
        state = case / "state"
        out = case / "out"
        assert ingest(
            case, state, window, transfers_path, positions_path, fees
        ).returncode == 0
        assert close(case, state, window, fees, out).returncode == 0
        payload = read_json(out / "positions.json")
        assert sum(item["net_minor"] for item in payload["positions"]) == 0
        statement = case / "bank.xml"
        statement.write_text(
            bank_xml(
                window,
                bank_records_from_positions(window, payload["positions"]),
            ),
            encoding="utf-8",
        )
        assert reconcile(
            state=state, window=window, fees=fees, statement=statement, out=out
        ).returncode == 0
        assert seal(state=state, window=window, fees=fees).returncode == 0
        spool = case / "spool"
        db = case / "gateway.db"
        assert dispatch_window(
            state=state, window=window, fees=fees, spool=spool
        ).returncode == 0
        assert run_gateway("init", "--db", db).returncode == 0
        assert run_gateway("run", "--db", db, "--spool", spool, "--once").returncode == 0
        assert verify(state=state, window=window, fees=fees, out=out).returncode == 0
        assert gateway_verify_window(
            state=state, window=window, fees=fees, spool=spool, gateway_db=db
        ).returncode == 0


def _app_root() -> Path:
    paths = os.environ.get("CLEARING_PYTHONPATH") or os.environ.get(
        "PYTHONPATH", "/app/src"
    )
    for part in paths.split(os.pathsep):
        candidate = Path(part).resolve()
        if (candidate / "settlement_gateway").exists():
            return candidate.parent
    return Path("/app")


def _tree_files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def _mojaloop_node() -> str:
    node = os.environ.get("MOJALOOP_NODE") or shutil.which("node")
    assert node, "the Node runtime required by the real Mojaloop baseline is unavailable"
    return node


def _run_mojaloop_tool(
    *args: object, timeout: int = 300
) -> subprocess.CompletedProcess[str]:
    app = _app_root()
    tool = app / "tools" / "mojaloop-baseline" / "run.js"
    env = os.environ.copy()
    return subprocess.run(
        [_mojaloop_node(), str(tool), *map(str, args)],
        cwd=str(app),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _mojaloop_fixture(
    tmp_path: Path,
    windows: list[dict[str, Any]],
    *,
    name: str = "mojaloop-fixture.json",
) -> Path:
    template = json.loads(LEGACY_STATE.read_text(encoding="utf-8"))
    template_window = next(iter(template["windows"].values()))
    fees_digest = template_window["fees_digest"]
    fee_account = template_window.get("fee_account", "CLEARING_FEES")
    entries: list[dict[str, Any]] = []
    for index, spec in enumerate(windows):
        date_value = spec["date"]
        currency = spec["currency"]
        amount = spec["amount"]
        payer = spec["payer"]
        payee = spec["payee"]
        transfer_id = spec["transfer_id"]
        model_id = 1 if currency == "USD" else 2
        positions = [
            {
                "amount_minor": -amount,
                "currency": currency,
                "participant": payer,
                "revision": 1,
                "role": "PAYER",
                "transfer_id": transfer_id,
                "window": date_value,
            },
            {
                "amount_minor": amount + int(spec.get("payee_delta", 0)),
                "currency": currency,
                "participant": payee,
                "revision": 1,
                "role": "PAYEE",
                "transfer_id": transfer_id,
                "window": date_value,
            },
        ]
        transfers = [
            {
                "currency": currency,
                "gross_minor": amount,
                "occurred_at": f"{date_value}T12:00:00.000000Z",
                "payee": payee,
                "payer": payer,
                "revision": 1,
                "transfer_id": transfer_id,
                "window": date_value,
            }
        ]
        models = [
            {
                "settlementModelId": model_id,
                "name": f"DEFERREDNET{currency}",
                "isActive": True,
                "settlementGranularity": "NET",
                "settlementInterchange": "MULTILATERAL",
                "settlementDelay": "DEFERRED",
                "currencyId": currency,
                "requireLiquidityCheck": True,
                "ledgerAccountTypeId": 1,
                "autoPositionReset": True,
            }
        ]
        legacy = {
            "closed": True,
            "fee_account": fee_account,
            "fees_digest": fees_digest,
            "files": [],
            "pending_close": None,
            "positions": positions,
            "reconciliation": None,
            "run_id": f"legacy-mojaloop-{date_value}",
            "sealed": False,
            "settled": {
                transfer_id: {
                    "currency": currency,
                    "fee_minor": 0,
                    "gross_minor": amount,
                    "payee": payee,
                    "payer": payer,
                    "revision": 1,
                    "window": date_value,
                }
            },
            "transfers": transfers,
        }
        entries.append(
            {
                "facade_window_id": 9000 + index,
                "date": date_value,
                "models": models,
                "positions": positions,
                "transfers": transfers,
                "legacy": legacy,
            }
        )
    fixture = {
        "schema": "mojaloop-baseline-fixture-v1",
        "windows": entries,
    }
    path = tmp_path / name
    path.write_text(json.dumps(fixture), encoding="utf-8")
    return path


def _run_mojaloop_baseline(
    tmp_path: Path,
    windows: list[dict[str, Any]],
    *,
    prefix: str,
    name: str = "fixture.json",
) -> tuple[Path, Path, subprocess.CompletedProcess[str]]:
    fixture = _mojaloop_fixture(tmp_path, windows, name=name)
    directory = tmp_path / prefix
    directory.mkdir(parents=True, exist_ok=True)
    out = directory / "baseline.json"
    trace = directory / "trace.json"
    result = _run_mojaloop_tool(
        "--fixture",
        fixture,
        "--template",
        LEGACY_STATE,
        "--out",
        out,
        "--trace",
        trace,
    )
    return out, trace, result


def test_mojaloop_check_requires_a_sealed_window(tmp_path: Path) -> None:
    window = "2026-06-01"
    fees, state, _out = one_usd_window(tmp_path, window)
    result = mojaloop_check_window(
        state=state,
        window=window,
        fees=fees,
        snapshot=MOJALOOP_CASES / "balanced.json",
        out=tmp_path / "mojaloop",
    )
    assert result.returncode != 0


def test_mojaloop_balanced_upstream_case_allows_dispatch(tmp_path: Path) -> None:
    window = "2026-06-01"
    fees, state, _out = zero_fee_window(tmp_path, window)
    result = mojaloop_check_window(
        state=state,
        window=window,
        fees=fees,
        snapshot=MOJALOOP_CASES / "balanced.json",
        out=tmp_path / "mojaloop",
    )
    assert result.returncode == 0, result.stderr
    doc = read_json(tmp_path / "mojaloop" / "upstream_check.json")
    assert doc["matched"] is True
    assert doc["total_guard"] == "pass"
    assert doc["participant_complete"] is True
    assert dispatch_window(
        state=state, window=window, fees=fees, spool=tmp_path / "spool"
    ).returncode == 0


def test_mojaloop_unbalanced_upstream_case_rejected(tmp_path: Path) -> None:
    window = "2026-06-01"
    fees, state, _out = zero_fee_window(tmp_path, window)
    result = mojaloop_check_window(
        state=state,
        window=window,
        fees=fees,
        snapshot=MOJALOOP_CASES / "unbalanced.json",
        out=tmp_path / "mojaloop",
    )
    assert result.returncode == 0, result.stderr
    doc = read_json(tmp_path / "mojaloop" / "upstream_check.json")
    assert doc["matched"] is False
    assert doc["total_guard"] == "fail"
    assert dispatch_window(
        state=state, window=window, fees=fees, spool=tmp_path / "spool"
    ).returncode != 0


def test_mojaloop_null_upstream_case_rejected(tmp_path: Path) -> None:
    window = "2026-06-01"
    fees, state, _out = zero_fee_window(tmp_path, window)
    result = mojaloop_check_window(
        state=state,
        window=window,
        fees=fees,
        snapshot=MOJALOOP_CASES / "null.json",
        out=tmp_path / "mojaloop",
    )
    assert result.returncode == 0, result.stderr
    doc = read_json(tmp_path / "mojaloop" / "upstream_check.json")
    assert doc["matched"] is False
    assert doc["total_guard"] in {"fail", "no_row"}


def test_mojaloop_paired_missing_zero_sum_rejected(tmp_path: Path) -> None:
    window = "2026-06-01"
    fees, state, _out = zero_fee_window(tmp_path, window)
    snapshot = json.loads((MOJALOOP_CASES / "balanced.json").read_text(encoding="utf-8"))
    snapshot["positions"] = []
    snapshot_path = tmp_path / "paired-missing.json"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    result = mojaloop_check_window(
        state=state,
        window=window,
        fees=fees,
        snapshot=snapshot_path,
        out=tmp_path / "mojaloop",
    )
    assert result.returncode == 0, result.stderr
    doc = read_json(tmp_path / "mojaloop" / "upstream_check.json")
    assert doc["matched"] is False
    assert doc["total_guard"] == "pass"
    assert doc["participant_complete"] is False
    assert dispatch_window(
        state=state, window=window, fees=fees, spool=tmp_path / "spool"
    ).returncode != 0


def test_mojaloop_extra_participant_is_rejected(tmp_path: Path) -> None:
    window = "2026-06-01"
    fees, state, _out = zero_fee_window(tmp_path, window)
    snapshot = json.loads((MOJALOOP_CASES / "balanced.json").read_text(encoding="utf-8"))
    snapshot["positions"][1]["net_minor"] = 9999
    snapshot["positions"].append(
        {"currency": "USD", "participant": "EXTRA", "net_minor": 1}
    )
    snapshot_path = tmp_path / "extra.json"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    result = mojaloop_check_window(
        state=state,
        window=window,
        fees=fees,
        snapshot=snapshot_path,
        out=tmp_path / "mojaloop",
    )
    assert result.returncode == 0, result.stderr
    doc = read_json(tmp_path / "mojaloop" / "upstream_check.json")
    assert doc["matched"] is False
    assert doc["total_guard"] == "pass"
    assert doc["participant_complete"] is False


def test_mojaloop_bad_upstream_commit_is_rejected(tmp_path: Path) -> None:
    window = "2026-06-01"
    fees, state, _out = zero_fee_window(tmp_path, window)
    snapshot = json.loads((MOJALOOP_CASES / "balanced.json").read_text(encoding="utf-8"))
    snapshot["upstream"]["commit"] = "0" * 40
    snapshot_path = tmp_path / "bad-commit.json"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    result = mojaloop_check_window(
        state=state,
        window=window,
        fees=fees,
        snapshot=snapshot_path,
        out=tmp_path / "mojaloop",
    )
    assert result.returncode != 0


def test_mojaloop_check_failpoint_recovers(tmp_path: Path) -> None:
    window = "2026-06-01"
    fees, state, _out = zero_fee_window(tmp_path, window)
    out = tmp_path / "mojaloop"
    failed = run_cli(
        "mojaloop-check",
        "--state",
        state,
        "--window",
        window,
        "--fees",
        fees,
        "--snapshot",
        MOJALOOP_CASES / "balanced.json",
        "--out",
        out,
        env={"CLEARING_FAILPOINT": "mojaloop_after_output"},
    )
    assert failed.returncode == 77
    assert recover(state=state).returncode == 0
    assert mojaloop_check_window(
        state=state,
        window=window,
        fees=fees,
        snapshot=MOJALOOP_CASES / "balanced.json",
        out=out,
    ).returncode == 0
    assert dispatch_window(
        state=state, window=window, fees=fees, spool=tmp_path / "spool"
    ).returncode == 0


def test_mojaloop_upstream_source_is_immutable() -> None:
    app_vendor = _app_root() / "vendor" / "mojaloop" / "central-settlement"
    original = MOJALOOP_ORIGINAL / "central-settlement"
    assert _tree_files(app_vendor) == _tree_files(original)


def test_mojaloop_baseline_tool_is_immutable() -> None:
    root = _app_root() / "tools" / "mojaloop-baseline"
    expected = read_json(MOJALOOP_BASELINE_HASHES)
    actual = {
        name: hashlib.sha256(data).hexdigest()
        for name, data in _tree_files(root).items()
    }
    assert actual == expected


def test_missing_fee_rule_is_rejected_at_ingest(tmp_path: Path) -> None:
    fees = fees_file(tmp_path / "fees.yaml")
    window = "2026-03-20"
    euro = transfer(window, "E1", 1, "100.00", currency="EUR")
    euro_positions = positions(window, "E1", 1, "100.00", currency="EUR")
    transfers_path, positions_path = batch(tmp_path / "data", "data", [euro], euro_positions)
    state = tmp_path / "state"
    result = ingest(tmp_path, state, window, transfers_path, positions_path, fees)
    assert result.returncode != 0
    assert not (state / "state.json").exists()

def test_mojaloop_visible_baseline_fixture_is_valid() -> None:
    data = read_json(_app_root() / "legacy" / "mojaloop-baseline.json")
    assert data["schema"] == "mojaloop-baseline-fixture-v1"
    assert len(data["windows"]) == 2


def test_mojaloop_upstream_facade_regression_passes() -> None:
    result = _run_mojaloop_tool("--selftest")
    assert result.returncode == 0, result.stderr
    assert "# pass  85" in result.stdout


def test_mojaloop_real_facade_ordinary_fx_trace(tmp_path: Path) -> None:
    windows = [
        {
            "date": "2026-08-01",
            "currency": "USD",
            "amount": 10000,
            "payer": "MOJA-USD-PAYER",
            "payee": "MOJA-USD-PAYEE",
            "transfer_id": "MOJA-USD-T1",
        },
        {
            "date": "2026-08-02",
            "currency": "JPY",
            "amount": 10000,
            "payer": "MOJA-JPY-PAYER",
            "payee": "MOJA-JPY-PAYEE",
            "transfer_id": "MOJA-JPY-T1",
        },
    ]
    baseline, trace_path, result = _run_mojaloop_baseline(tmp_path, windows, prefix="trace")
    assert result.returncode == 0, result.stderr
    trace = read_json(trace_path)
    assert trace["errors"] == []
    assert len(trace["windows"]) == 2
    for window in trace["windows"]:
        assert window["closed"] is True
        sql = " ".join(window["sql"])
        assert "transferFulfilment" in sql
        assert "fxTransferFulfilment" in sql
        assert "participantPositionChange" in sql
        assert "tmp_swc_agg" in sql
        assert "GROUP BY" in sql
        assert "SUM(amount) AS amount" in sql
        assert len(window["contentRows"]) == 1
        assert len(window["contentStateChangeRows"]) == 1
        assert window["rollbacks"] == []
    state = read_json(baseline)
    assert "2026-08-01" in state["windows"]
    assert "2026-08-02" in state["windows"]
    assert state["windows"]["2026-08-01"]["positions"][0]["currency"] == "USD"
    assert state["windows"]["2026-08-02"]["positions"][0]["currency"] == "JPY"


def test_mojaloop_real_facade_unbalanced_rolls_back(tmp_path: Path) -> None:
    windows = [
        {
            "date": "2026-08-03",
            "currency": "USD",
            "amount": 10000,
            "payer": "MOJA-BAD-PAYER",
            "payee": "MOJA-BAD-PAYEE",
            "transfer_id": "MOJA-BAD-T1",
            "payee_delta": 1,
        }
    ]
    fixture = _mojaloop_fixture(tmp_path, windows)
    out = tmp_path / "bad-baseline.json"
    trace_path = tmp_path / "bad-trace.json"
    result = _run_mojaloop_tool(
        "--fixture",
        fixture,
        "--template",
        LEGACY_STATE,
        "--out",
        out,
        "--trace",
        trace_path,
        "--strict",
    )
    assert result.returncode != 0
    trace = read_json(trace_path)
    assert len(trace["errors"]) == 1
    assert "not balanced" in trace["errors"][0]["error"]
    assert trace["rollbacks"]
    assert trace["windows"][0]["closed"] is False
    assert trace["windows"][0]["rollbacks"]
    assert "2026-08-03" not in read_json(out)["windows"]


def test_mojaloop_real_baseline_migrates(tmp_path: Path) -> None:
    windows = [
        {
            "date": "2026-08-01",
            "currency": "USD",
            "amount": 10000,
            "payer": "MOJA-MIG-PAYER",
            "payee": "MOJA-MIG-PAYEE",
            "transfer_id": "MOJA-MIG-T1",
        },
        {
            "date": "2026-08-02",
            "currency": "JPY",
            "amount": 10000,
            "payer": "MOJA-MIG-JPY-PAYER",
            "payee": "MOJA-MIG-JPY-PAYEE",
            "transfer_id": "MOJA-MIG-JPY-T1",
        },
    ]
    baseline, _trace, result = _run_mojaloop_baseline(tmp_path, windows, prefix="migrate")
    assert result.returncode == 0, result.stderr
    state = tmp_path / "state"
    migrated = run_cli(
        "migrate", "--legacy-state", baseline, "--state", state
    )
    assert migrated.returncode == 0, migrated.stderr
    doc = read_json(state / "state.json")
    assert {"2026-04-01", "2026-08-01", "2026-08-02"} <= set(doc["windows"])
    assert doc["windows"]["2026-08-01"]["closed"] is True
    assert doc["windows"]["2026-08-02"]["positions"][0]["currency"] == "JPY"
    assert isinstance(doc.get("migration"), dict)


def test_mojaloop_incremental_merge_and_idempotent(tmp_path: Path) -> None:
    first = [
        {
            "date": "2026-09-01",
            "currency": "USD",
            "amount": 10000,
            "payer": "MOJA-INC-PAYER",
            "payee": "MOJA-INC-PAYEE",
            "transfer_id": "MOJA-INC-T1",
        }
    ]
    second = [
        {
            "date": "2026-09-02",
            "currency": "JPY",
            "amount": 20000,
            "payer": "MOJA-INC2-PAYER",
            "payee": "MOJA-INC2-PAYEE",
            "transfer_id": "MOJA-INC2-T1",
        }
    ]
    one, _t1, result = _run_mojaloop_baseline(tmp_path, first, prefix="one")
    assert result.returncode == 0, result.stderr
    state = tmp_path / "state"
    assert run_cli("migrate", "--legacy-state", one, "--state", state).returncode == 0
    two, _t2, result = _run_mojaloop_baseline(tmp_path, second, prefix="two")
    assert result.returncode == 0, result.stderr
    merged = run_cli(
        "migrate", "--legacy-state", two, "--state", state, "--incremental"
    )
    assert merged.returncode == 0, merged.stderr
    doc = read_json(state / "state.json")
    assert {"2026-09-01", "2026-09-02"} <= set(doc["windows"])
    again = run_cli(
        "migrate", "--legacy-state", two, "--state", state, "--incremental"
    )
    assert again.returncode == 0, again.stderr
    assert json.loads(again.stdout)["noop"] is True


def test_mojaloop_incremental_conflict_is_rejected(tmp_path: Path) -> None:
    first = [
        {
            "date": "2026-10-01",
            "currency": "USD",
            "amount": 10000,
            "payer": "MOJA-CONF-PAYER",
            "payee": "MOJA-CONF-PAYEE",
            "transfer_id": "MOJA-CONF-T1",
        }
    ]
    one, _t1, result = _run_mojaloop_baseline(tmp_path, first, prefix="one")
    assert result.returncode == 0, result.stderr
    state = tmp_path / "state"
    assert run_cli("migrate", "--legacy-state", one, "--state", state).returncode == 0
    before = (state / "state.json").read_bytes()
    conflicting = json.loads(one.read_text(encoding="utf-8"))
    conflicting["windows"]["2026-10-01"]["positions"][0]["amount_minor"] = -20000
    conflicting_path = tmp_path / "conflicting.json"
    conflicting_path.write_text(json.dumps(conflicting), encoding="utf-8")
    result = run_cli(
        "migrate",
        "--legacy-state",
        conflicting_path,
        "--state",
        state,
        "--incremental",
    )
    assert result.returncode != 0
    assert (state / "state.json").read_bytes() == before


def test_mojaloop_incremental_failpoint_recovers(tmp_path: Path) -> None:
    first = [
        {
            "date": "2026-11-01",
            "currency": "USD",
            "amount": 10000,
            "payer": "MOJA-FP-PAYER",
            "payee": "MOJA-FP-PAYEE",
            "transfer_id": "MOJA-FP-T1",
        }
    ]
    second = [
        {
            "date": "2026-11-02",
            "currency": "USD",
            "amount": 10000,
            "payer": "MOJA-FP2-PAYER",
            "payee": "MOJA-FP2-PAYEE",
            "transfer_id": "MOJA-FP2-T1",
        }
    ]
    one, _t1, result = _run_mojaloop_baseline(tmp_path, first, prefix="one")
    assert result.returncode == 0, result.stderr
    state = tmp_path / "state"
    assert run_cli("migrate", "--legacy-state", one, "--state", state).returncode == 0
    two, _t2, result = _run_mojaloop_baseline(tmp_path, second, prefix="two")
    assert result.returncode == 0, result.stderr
    crashed = run_cli(
        "migrate",
        "--legacy-state",
        two,
        "--state",
        state,
        "--incremental",
        env={"CLEARING_FAILPOINT": "migrate_after_state"},
    )
    assert crashed.returncode == 77
    assert recover(state=state).returncode == 0
    retried = run_cli(
        "migrate", "--legacy-state", two, "--state", state, "--incremental"
    )
    assert retried.returncode == 0, retried.stderr
    doc = read_json(state / "state.json")
    assert "2026-11-02" in doc["windows"]


def test_mojaloop_live_cutover_preserves_new_window(tmp_path: Path) -> None:
    old_one = [
        {
            "date": "2026-12-01",
            "currency": "USD",
            "amount": 10000,
            "payer": "MOJA-CUT-PAYER",
            "payee": "MOJA-CUT-PAYEE",
            "transfer_id": "MOJA-CUT-T1",
        }
    ]
    old_two = [
        {
            "date": "2026-12-02",
            "currency": "JPY",
            "amount": 30000,
            "payer": "MOJA-CUT2-PAYER",
            "payee": "MOJA-CUT2-PAYEE",
            "transfer_id": "MOJA-CUT2-T1",
        }
    ]
    one, _t1, result = _run_mojaloop_baseline(tmp_path, old_one, prefix="one")
    assert result.returncode == 0, result.stderr
    state = tmp_path / "state"
    assert run_cli("migrate", "--legacy-state", one, "--state", state).returncode == 0
    live_window = "2026-12-03"
    transfers_path, positions_path = batch(
        tmp_path / "live",
        "live",
        [transfer(live_window, "LIVE-T1", 1, "50.00")],
        positions(live_window, "LIVE-T1", 1, "50.00"),
    )
    ing = ingest(
        tmp_path, state, live_window, transfers_path, positions_path, LEGACY_FEES
    )
    assert ing.returncode == 0, ing.stderr
    closed = close(tmp_path, state, live_window, LEGACY_FEES, tmp_path / "live-out")
    assert closed.returncode == 0, closed.stderr
    two, _t2, result = _run_mojaloop_baseline(tmp_path, old_two, prefix="two")
    assert result.returncode == 0, result.stderr
    merged = run_cli(
        "migrate", "--legacy-state", two, "--state", state, "--incremental"
    )
    assert merged.returncode == 0, merged.stderr
    doc = read_json(state / "state.json")
    assert live_window in doc["windows"]
    assert doc["windows"][live_window]["closed"] is True
    assert doc["windows"][live_window]["positions"][0]["transfer_id"] == "LIVE-T1"
    assert "2026-12-02" in doc["windows"]
