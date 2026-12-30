"""Deliberately incomplete first version of the clearing window pipeline."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from tieout.money import normalize_currency, parse_amount

from . import __version__ as ENGINE_VERSION


def _bytes(path: str | Path) -> bytes:
    return Path(path).read_bytes()


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _load_fees(path: str | Path) -> dict[str, Any]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    cutoff = str(data["cutoff_utc"])
    fee_account = str(data["fee_account"])
    currencies: dict[str, dict[str, Any]] = {}
    for code, rule in data["currencies"].items():
        currencies[normalize_currency(code)] = {
            "rate_bps": int(rule["rate_bps"]),
            "fixed_minor": int(rule["fixed_minor"]),
            "min_minor": int(rule["min_minor"]),
            "max_minor": None if rule["max_minor"] is None else int(rule["max_minor"]),
        }
    canonical = {
        "version": int(data["version"]),
        "cutoff_utc": cutoff,
        "fee_account": fee_account,
        "currencies": currencies,
    }
    return {**canonical, "digest": _digest(canonical)}


def _rows(path: str | Path, expected: list[str]) -> list[dict[str, str]]:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != expected:
            raise ValueError(f"unexpected columns in {path}: {reader.fieldnames}")
        return [row for row in reader]


def _state_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "state.json"


def _read_state(state_dir: str | Path) -> dict[str, Any]:
    path = _state_path(state_dir)
    if not path.exists():
        return {"windows": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_state(state_dir: str | Path, state: dict[str, Any]) -> None:
    path = _state_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def ingest(
    *,
    state_dir: str | Path,
    window: str,
    transfers_path: str | Path,
    positions_path: str | Path,
    fees_path: str | Path,
) -> dict[str, Any]:
    fees = _load_fees(fees_path)
    state = _read_state(state_dir)
    ws = state["windows"].setdefault(
        window,
        {
            "fees_digest": fees["digest"],
            "fee_account": fees["fee_account"],
            "cutoff_utc": fees["cutoff_utc"],
            "transfers": {},
            "positions": {},
            "files": [],
            "closed": False,
            "run_id": None,
            "sealed": False,
            "reconciliation": None,
            "pending_close": None,
        },
    )
    transfers = _rows(
        transfers_path,
        ["window", "transfer_id", "revision", "currency", "gross", "payer", "payee", "occurred_at"],
    )
    positions = _rows(
        positions_path,
        ["window", "transfer_id", "revision", "currency", "role", "participant", "amount"],
    )
    for row in transfers:
        currency = normalize_currency(row["currency"])
        ws["transfers"][row["transfer_id"]] = {
            "window": row["window"],
            "transfer_id": row["transfer_id"],
            "revision": int(row["revision"]),
            "currency": currency,
            "gross_minor": parse_amount(row["gross"], currency),
            "payer": row["payer"],
            "payee": row["payee"],
            "occurred_at": row["occurred_at"],
        }
    for row in positions:
        currency = normalize_currency(row["currency"])
        ws["positions"].setdefault(row["transfer_id"], {})[row["role"]] = {
            "window": row["window"],
            "transfer_id": row["transfer_id"],
            "revision": int(row["revision"]),
            "currency": currency,
            "role": row["role"],
            "participant": row["participant"],
            "amount_minor": parse_amount(row["amount"], currency),
        }
    ws["files"].extend(
        [
            {
                "kind": "transfers",
                "name": Path(transfers_path).name,
                "sha256": hashlib.sha256(_bytes(transfers_path)).hexdigest(),
                "rows": len(transfers),
            },
            {
                "kind": "positions",
                "name": Path(positions_path).name,
                "sha256": hashlib.sha256(_bytes(positions_path)).hexdigest(),
                "rows": len(positions),
            },
        ]
    )
    _write_state(state_dir, state)
    return {
        "window": window,
        "transfers_loaded": len(transfers),
        "positions_loaded": len(positions),
    }


def _fee(gross: int, rule: dict[str, Any]) -> int:
    if gross == 0:
        return 0
    amount = int(gross * int(rule["rate_bps"]) / 10_000 + 0.5) + int(rule["fixed_minor"])
    amount = max(int(rule["min_minor"]), amount)
    if rule["max_minor"] is not None:
        amount = min(int(rule["max_minor"]), amount)
    return amount


def close(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    fees = _load_fees(fees_path)
    state = _read_state(state_dir)
    ws = state["windows"][window]
    ledger: list[dict[str, Any]] = []
    aggregate: dict[tuple[str, str], int] = defaultdict(int)
    totals: dict[str, int] = defaultdict(int)
    for transfer in ws["transfers"].values():
        roles = ws["positions"].get(transfer["transfer_id"], {})
        payer = roles["PAYER"]
        payee = roles["PAYEE"]
        rule = fees["currencies"][transfer["currency"]]
        fee = _fee(transfer["gross_minor"], rule)
        postings = [
            {"role": "PAYER", "participant": payer["participant"], "amount_minor": -transfer["gross_minor"]},
            {"role": "PAYEE", "participant": payee["participant"], "amount_minor": transfer["gross_minor"] - fee},
            {"role": "FEE", "participant": fees["fee_account"], "amount_minor": fee},
        ]
        for posting in postings:
            aggregate[(transfer["currency"], posting["participant"])] += posting["amount_minor"]
            totals[transfer["currency"]] += posting["amount_minor"]
        ledger.append(
            {
                "transfer_id": transfer["transfer_id"],
                "revision": transfer["revision"],
                "prior_revision": None,
                "currency": transfer["currency"],
                "target_gross_minor": transfer["gross_minor"],
                "target_fee_minor": fee,
                "prior_gross_minor": 0,
                "prior_fee_minor": 0,
                "postings": postings,
            }
        )
    positions = [
        {"currency": currency, "participant": participant, "net_minor": amount}
        for (currency, participant), amount in aggregate.items()
        if amount != 0
    ]
    payload = {
        "window": window,
        "engine_version": ENGINE_VERSION,
        "fees_digest": fees["digest"],
        "cutoff_utc": fees["cutoff_utc"],
        "fee_account": fees["fee_account"],
        "ledger": ledger,
        "positions": {
            "window": window,
            "positions": positions,
            "currency_totals": [
                {"currency": currency, "net_minor": total}
                for currency, total in totals.items()
            ],
        },
        "breaks": [],
    }
    run_id = _digest(payload)
    manifest = {
        "window": window,
        "run_id": run_id,
        "engine_version": ENGINE_VERSION,
        "fees_digest": fees["digest"],
        "cutoff_utc": fees["cutoff_utc"],
        "fee_account": fees["fee_account"],
        "prior_windows": [],
        "counts": {
            "settled_transfers": len(ledger),
            "breaks": 0,
            "currencies": len(totals),
        },
        "currencies": list(totals),
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "manifest.json": manifest,
        "positions.json": payload["positions"],
        "ledger.json": {"window": window, "entries": ledger},
        "breaks.json": [],
        "sources.json": {"window": window, "files": ws["files"]},
        "audit.json": {
            "window": window,
            "run_id": run_id,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "command": "close",
        },
    }
    for name, value in files.items():
        (out / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    ws["closed"] = True
    ws["run_id"] = run_id
    _write_state(state_dir, state)
    return {"window": window, "run_id": run_id, "out": str(out)}


def reconcile(
    *,
    state_dir: str | Path,
    window: str,
    statement_path: str | Path,
    fees_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    fees = _load_fees(fees_path)
    state = _read_state(state_dir)
    ws = state["windows"][window]
    if not ws["closed"]:
        raise ValueError("window is not closed")
    payload = {
        "window": window,
        "run_id": "legacy-recon",
        "ledger_run_id": ws["run_id"],
        "matched": True,
        "statement_sha256": hashlib.sha256(_bytes(statement_path)).hexdigest(),
        "matches": [],
        "breaks": [],
        "excluded": {},
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "reconciliation.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    ws["reconciliation"] = {"matched": True, "run_id": "legacy-recon", "ledger_run_id": ws["run_id"]}
    _write_state(state_dir, state)
    return payload


def seal(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
) -> dict[str, Any]:
    state = _read_state(state_dir)
    ws = state["windows"][window]
    ws["sealed"] = True
    _write_state(state_dir, state)
    return {"window": window, "sealed": True, "run_id": ws.get("run_id")}


def verify(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    state = _read_state(state_dir)
    ws = state["windows"][window]
    return {"window": window, "verified": True, "sealed": ws.get("sealed", False)}


def recover(*, state_dir: str | Path) -> dict[str, Any]:
    return {"cleared_pending": [], "state_dir": str(state_dir)}


def migrate(
    *,
    legacy_state_path: str | Path,
    state_dir: str | Path,
    incremental: bool = False,
) -> dict[str, Any]:
    source = Path(legacy_state_path)
    target = Path(state_dir) / "state.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return {"window": None, "run_id": None, "noop": False, "migrated_windows": 1}


def dispatch(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    spool: str | Path,
) -> dict[str, Any]:
    state = _read_state(state_dir)
    ws = state["windows"][window]
    outbox = Path(spool) / "outbox"
    outbox.mkdir(parents=True, exist_ok=True)
    batch_id = f"{window}-legacy"
    (outbox / f"{batch_id}.json").write_text(
        json.dumps({"batch_id": batch_id, "window": window, "run_id": ws.get("run_id")}),
        encoding="utf-8",
    )
    return {"window": window, "run_id": ws.get("run_id"), "batch_id": batch_id, "noop": False}


def gateway_verify(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    spool: str | Path,
    gateway_db: str | Path,
) -> dict[str, Any]:
    return {"window": window, "verified": True}


def mojaloop_check(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    snapshot_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    return {
        "window": window,
        "matched": True,
        "total_guard": "pass",
        "participant_complete": True,
    }
