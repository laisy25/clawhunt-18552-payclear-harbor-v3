"""Ingest and close the clearing windows without losing exact-money invariants."""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

from tieout.connectors import read_source
from tieout.engine import reconcile as tieout_reconcile
from tieout.errors import ConnectorError, InputError, InvariantError, SpecError
from tieout.money import format_amount
from tieout.spec import parse_spec

from . import __version__ as ENGINE_VERSION
from .config import (
    canonical_json,
    fee_for,
    load_fees,
    parse_window,
    sha256_bytes,
    utc_now,
)
from .csvio import read_positions, read_transfers
from .errors import ConflictError, DataError, InternalInvariantError, StateError
from .state import (
    LEGACY_STATE_SCHEMA,
    STATE_FILE,
    STATE_SCHEMA,
    append_audit,
    atomic_write_text,
    new_window,
    read_legacy_state,
    read_state,
    write_state,
)


def _read_bytes(path: str | Path) -> bytes:
    target = Path(path)
    try:
        return target.read_bytes()
    except OSError as exc:
        raise DataError(f"cannot read {target}: {exc}") from exc


def _json_bytes(value: Any) -> bytes:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    return text.encode("utf-8")


def _transfer_map(windows: dict[str, Any]) -> dict[tuple[str, int], dict[str, Any]]:
    result: dict[tuple[str, int], dict[str, Any]] = {}
    for window_state in windows.values():
        for transfer in window_state.get("transfers", []):
            key = (transfer["transfer_id"], transfer["revision"])
            if key in result:
                raise InternalInvariantError(
                    f"duplicate transfer key {key} in state"
                )
            result[key] = transfer
    return result


def _position_map(windows: dict[str, Any]) -> dict[tuple[str, int, str], dict[str, Any]]:
    result: dict[tuple[str, int, str], dict[str, Any]] = {}
    for window_state in windows.values():
        for position in window_state.get("positions", []):
            key = (position["transfer_id"], position["revision"], position["role"])
            if key in result:
                raise InternalInvariantError(f"duplicate position key {key} in state")
            result[key] = position
    return result


def _check_immutable_identity(
    existing: dict[tuple[str, int], dict[str, Any]],
    incoming: list[dict[str, Any]],
) -> None:
    by_transfer: dict[str, tuple[str, str, str]] = {}
    for transfer in existing.values():
        identity = (transfer["currency"], transfer["payer"], transfer["payee"])
        previous = by_transfer.get(transfer["transfer_id"])
        if previous is not None and previous != identity:
            raise ConflictError(
                f"transfer {transfer['transfer_id']!r} changes currency, payer or payee"
            )
        by_transfer[transfer["transfer_id"]] = identity
    for transfer in incoming:
        identity = (transfer["currency"], transfer["payer"], transfer["payee"])
        previous = by_transfer.get(transfer["transfer_id"])
        if previous is not None and previous != identity:
            raise ConflictError(
                f"transfer {transfer['transfer_id']!r} changes currency, payer or payee"
            )
        by_transfer[transfer["transfer_id"]] = identity


def ingest(
    *,
    state_dir: str | Path,
    window: str,
    transfers_path: str | Path,
    positions_path: str | Path,
    fees_path: str | Path,
) -> dict[str, Any]:
    window = parse_window(window)
    fees = load_fees(fees_path)
    state = read_state(state_dir)
    windows: dict[str, Any] = state["windows"]
    ws = windows.get(window)

    for other in windows.values():
        if other.get("fee_account") != fees["fee_account"]:
            raise ConflictError("fee_account must not change between windows")
    if ws is not None:
        if ws.get("fees_digest") != fees["digest"]:
            raise ConflictError("fee schedule differs from the one already used for this window")
        if ws.get("fee_account") != fees["fee_account"]:
            raise ConflictError("fee_account changed for this window")

    transfer_bytes = _read_bytes(transfers_path)
    position_bytes = _read_bytes(positions_path)
    transfer_sha = sha256_bytes(transfer_bytes)
    position_sha = sha256_bytes(position_bytes)

    if ws is not None:
        transfer_seen = any(
            item.get("kind") == "transfers" and item.get("sha256") == transfer_sha
            for item in ws.get("files", [])
        )
        position_seen = any(
            item.get("kind") == "positions" and item.get("sha256") == position_sha
            for item in ws.get("files", [])
        )
        if transfer_seen and position_seen:
            return {
                "window": window,
                "transfers_added": 0,
                "positions_added": 0,
                "noop": True,
            }
        if ws.get("closed"):
            raise StateError(f"window {window} is closed; ingest adjustments in the next window")

    transfers, transfer_rows = read_transfers(transfers_path, window, fees["cutoff_utc"])
    positions, position_rows = read_positions(positions_path, window)
    for transfer in transfers:
        if transfer["currency"] not in fees["currencies"]:
            raise DataError(
                f"no fee rule for currency {transfer['currency']} on transfer "
                f"{transfer['transfer_id']!r}"
            )

    existing_transfers = _transfer_map(windows)
    existing_positions = _position_map(windows)
    _check_immutable_identity(existing_transfers, transfers)

    new_transfers: list[dict[str, Any]] = []
    for transfer in transfers:
        key = (transfer["transfer_id"], transfer["revision"])
        previous = existing_transfers.get(key)
        if previous is not None:
            if canonical_json(previous) != canonical_json(transfer):
                raise ConflictError(
                    f"conflicting transfer {transfer['transfer_id']!r} revision {transfer['revision']}"
                )
            continue
        new_transfers.append(transfer)

    new_positions: list[dict[str, Any]] = []
    for position in positions:
        key = (position["transfer_id"], position["revision"], position["role"])
        previous = existing_positions.get(key)
        if previous is not None:
            if canonical_json(previous) != canonical_json(position):
                raise ConflictError(
                    f"conflicting position for {position['transfer_id']!r} "
                    f"revision {position['revision']} role {position['role']}"
                )
            continue
        new_positions.append(position)

    if ws is None:
        ws = new_window(fees["digest"], fees["fee_account"])
        windows[window] = ws
    if not any(
        item.get("kind") == "transfers" and item.get("sha256") == transfer_sha
        for item in ws["files"]
    ):
        ws["files"].append(
            {
                "kind": "transfers",
                "name": Path(transfers_path).name,
                "sha256": transfer_sha,
                "rows": transfer_rows,
            }
        )
    if not any(
        item.get("kind") == "positions" and item.get("sha256") == position_sha
        for item in ws["files"]
    ):
        ws["files"].append(
            {
                "kind": "positions",
                "name": Path(positions_path).name,
                "sha256": position_sha,
                "rows": position_rows,
            }
        )
    ws["transfers"].extend(new_transfers)
    ws["positions"].extend(new_positions)
    write_state(state_dir, state)
    append_audit(
        state_dir,
        {
            "ts": utc_now().isoformat().replace("+00:00", "Z"),
            "action": "ingest",
            "window": window,
            "new_transfers": len(new_transfers),
            "new_positions": len(new_positions),
            "files": [
                item
                for item in ws["files"]
                if item["sha256"] in {transfer_sha, position_sha}
            ],
        },
    )
    return {
        "window": window,
        "transfers_added": len(new_transfers),
        "positions_added": len(new_positions),
        "noop": False,
    }


def _check_prior_windows_closed(windows: dict[str, Any], window: str) -> None:
    for other in sorted(windows):
        if other < window:
            other_state = windows[other]
            if other_state.get("closed"):
                continue
            if other_state.get("files") or other_state.get("transfers") or other_state.get("positions"):
                raise StateError(
                    f"cannot close {window}: earlier window {other} is still open"
                )
        elif other > window and windows[other].get("closed"):
            raise StateError(
                f"cannot close {window}: later window {other} is already closed"
            )


def _latest_settled(
    windows: dict[str, Any], window: str
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    latest: dict[str, dict[str, Any]] = {}
    used_windows: set[str] = set()
    for other in sorted(windows):
        if other >= window:
            continue
        if not windows[other].get("closed"):
            continue
        for transfer_id, settled in windows[other].get("settled", {}).items():
            current = latest.get(transfer_id)
            if current is None or settled["revision"] > current["revision"]:
                latest[transfer_id] = {**settled, "window": other}
    return latest, used_windows


def _build_breaks(
    ws: dict[str, Any],
    targets: list[dict[str, Any]],
    consumed_positions: set[tuple[str, int, str]],
) -> list[dict[str, Any]]:
    target_keys = {(item["transfer_id"], item["revision"]) for item in targets}
    breaks: list[dict[str, Any]] = []
    for transfer in ws.get("transfers", []):
        key = (transfer["transfer_id"], transfer["revision"])
        if key in target_keys:
            continue
        breaks.append(
            {
                "record_type": "transfer",
                "window": transfer["window"],
                "transfer_id": transfer["transfer_id"],
                "revision": transfer["revision"],
                "reason": "STALE_REVISION",
            }
        )
    for position in ws.get("positions", []):
        key = (position["transfer_id"], position["revision"], position["role"])
        if key in consumed_positions:
            continue
        breaks.append(
            {
                "record_type": "position",
                "window": position["window"],
                "transfer_id": position["transfer_id"],
                "revision": position["revision"],
                "role": position["role"],
                "participant": position["participant"],
                "currency": position["currency"],
                "amount_minor": position["amount_minor"],
                "reason": "ORPHAN_POSITION",
            }
        )
    breaks.sort(
        key=lambda item: (
            item["record_type"],
            item["transfer_id"],
            item["revision"],
            item.get("role", ""),
        )
    )
    return breaks


def _compute(
    state: dict[str, Any], window: str, fees: dict[str, Any]
) -> dict[str, Any]:
    windows = state["windows"]
    ws = windows[window]
    prior, _ = _latest_settled(windows, window)
    transfers = _transfer_map(windows)
    all_positions = _position_map(windows)

    by_transfer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for transfer in transfers.values():
        by_transfer[transfer["transfer_id"]].append(transfer)
    for transfer_id, revisions in by_transfer.items():
        identities = {
            (item["currency"], item["payer"], item["payee"]) for item in revisions
        }
        if len(identities) != 1:
            raise ConflictError(
                f"transfer {transfer_id!r} changes currency, payer or payee"
            )

    window_tids = sorted({item["transfer_id"] for item in ws.get("transfers", [])})
    targets: list[dict[str, Any]] = []
    for transfer_id in window_tids:
        eligible = [
            item for item in by_transfer[transfer_id] if item["window"] <= window
        ]
        if not eligible:
            continue
        target = max(eligible, key=lambda item: item["revision"])
        if target["window"] != window:
            continue
        targets.append(target)
    targets.sort(key=lambda item: (item["transfer_id"], item["revision"]))

    pos_index: dict[tuple[str, int, str], dict[str, Any]] = {}
    for position in ws.get("positions", []):
        key = (position["transfer_id"], position["revision"], position["role"])
        if key in pos_index:
            raise InternalInvariantError(f"duplicate position key {key} in state")
        pos_index[key] = position

    ledger: list[dict[str, Any]] = []
    settled: dict[str, dict[str, Any]] = {}
    consumed: set[tuple[str, int, str]] = set()
    aggregate: dict[tuple[str, str], int] = defaultdict(int)
    currency_totals: dict[str, int] = defaultdict(int)
    used_prior_windows: set[str] = set()
    used_currencies: set[str] = set()

    for target in targets:
        transfer_id = target["transfer_id"]
        revision = target["revision"]
        currency = target["currency"]
        gross = target["gross_minor"]
        previous = prior.get(transfer_id)
        if previous is not None and previous["revision"] >= revision:
            raise DataError(
                f"transfer {transfer_id!r} revision {revision} is not newer than settled "
                f"revision {previous['revision']}"
            )
        if previous is not None and previous["window"] > window:
            raise InternalInvariantError("prior settlement is in a future window")

        role_rows: dict[str, dict[str, Any]] = {}
        for role in ("PAYER", "PAYEE"):
            row = pos_index.get((transfer_id, revision, role))
            if row is None:
                raise DataError(
                    f"transfer {transfer_id!r} revision {revision} is missing {role} position"
                )
            role_rows[role] = row
        extra_keys = [
            key
            for key in pos_index
            if key[0] == transfer_id and key[1] == revision and key[2] not in role_rows
        ]
        if extra_keys:
            raise DataError(
                f"transfer {transfer_id!r} revision {revision} has unexpected position roles"
            )
        payer_row = role_rows["PAYER"]
        payee_row = role_rows["PAYEE"]
        if payer_row["currency"] != currency or payee_row["currency"] != currency:
            raise DataError(
                f"transfer {transfer_id!r} revision {revision} has a currency mismatch"
            )
        if payer_row["participant"] != target["payer"] or payee_row["participant"] != target["payee"]:
            raise DataError(
                f"transfer {transfer_id!r} revision {revision} has a participant mismatch"
            )
        if payer_row["amount_minor"] != -gross or payee_row["amount_minor"] != gross:
            raise DataError(
                f"transfer {transfer_id!r} revision {revision} positions do not match gross"
            )
        consumed.add((transfer_id, revision, "PAYER"))
        consumed.add((transfer_id, revision, "PAYEE"))

        rule = fees["currencies"].get(currency)
        if rule is None:
            raise DataError(f"no fee rule for currency {currency}")
        target_fee = fee_for(gross, rule)
        previous_gross = previous["gross_minor"] if previous else 0
        previous_fee = previous["fee_minor"] if previous else 0
        if previous is not None:
            used_prior_windows.add(previous["window"])

        payer_delta = -gross - (-previous_gross)
        payee_delta = (gross - target_fee) - (previous_gross - previous_fee)
        fee_delta = target_fee - previous_fee
        if payer_delta + payee_delta + fee_delta != 0:
            raise InternalInvariantError("postings do not sum to zero")

        postings = [
            {"role": "PAYER", "participant": target["payer"], "amount_minor": payer_delta},
            {"role": "PAYEE", "participant": target["payee"], "amount_minor": payee_delta},
            {"role": "FEE", "participant": fees["fee_account"], "amount_minor": fee_delta},
        ]
        ledger.append(
            {
                "transfer_id": transfer_id,
                "revision": revision,
                "prior_revision": previous["revision"] if previous else None,
                "currency": currency,
                "target_gross_minor": gross,
                "target_fee_minor": target_fee,
                "prior_gross_minor": previous_gross,
                "prior_fee_minor": previous_fee,
                "postings": postings,
            }
        )
        for posting in postings:
            aggregate[(currency, posting["participant"])] += posting["amount_minor"]
            currency_totals[currency] += posting["amount_minor"]
        used_currencies.add(currency)
        settled[transfer_id] = {
            "revision": revision,
            "window": window,
            "currency": currency,
            "gross_minor": gross,
            "fee_minor": target_fee,
            "payer": target["payer"],
            "payee": target["payee"],
        }

    for total in currency_totals.values():
        if total != 0:
            raise InternalInvariantError("net positions are not zero by currency")

    positions_payload = {
        "window": window,
        "positions": [
            {"currency": currency, "participant": participant, "net_minor": amount}
            for (currency, participant), amount in sorted(aggregate.items())
            if amount != 0
        ],
        "currency_totals": [
            {"currency": currency, "net_minor": total}
            for currency, total in sorted(currency_totals.items())
        ],
    }
    ledger_payload = {"window": window, "entries": ledger}
    breaks = _build_breaks(ws, targets, consumed)
    prior_windows = sorted(used_prior_windows)

    payload = {
        "window": window,
        "engine_version": ENGINE_VERSION,
        "fees_digest": fees["digest"],
        "cutoff_utc": fees["cutoff_utc"],
        "fee_account": fees["fee_account"],
        "prior_windows": prior_windows,
        "ledger": ledger_payload,
        "positions": positions_payload,
        "breaks": breaks,
    }
    run_id = sha256_bytes(canonical_json(payload).encode("utf-8"))
    manifest = {
        "window": window,
        "run_id": run_id,
        "engine_version": ENGINE_VERSION,
        "fees_digest": fees["digest"],
        "cutoff_utc": fees["cutoff_utc"],
        "fee_account": fees["fee_account"],
        "prior_windows": prior_windows,
        "counts": {
            "settled_transfers": len(ledger),
            "breaks": len(breaks),
            "currencies": len(used_currencies),
        },
        "currencies": sorted(used_currencies),
    }
    sources = {
        "window": window,
        "files": sorted(
            [
                {
                    "kind": item["kind"],
                    "name": item["name"],
                    "sha256": item["sha256"],
                    "rows": item["rows"],
                }
                for item in ws.get("files", [])
            ],
            key=lambda item: (item["kind"], item["name"], item["sha256"]),
        ),
    }
    return {
        "window": window,
        "run_id": run_id,
        "manifest": manifest,
        "positions": positions_payload,
        "ledger": ledger_payload,
        "breaks": breaks,
        "sources": sources,
        "settled": settled,
    }


def _write_outputs(
    out_dir: str | Path,
    result: dict[str, Any],
    started_at: str,
    finished_at: str,
) -> None:
    target = Path(out_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(
        tempfile.mkdtemp(prefix=f".{target.name}.out.", dir=target.parent)
    )
    try:
        audit = {
            "window": result["window"],
            "run_id": result["run_id"],
            "started_at": started_at,
            "finished_at": finished_at,
            "command": "close",
        }
        for name, value in (
            ("manifest.json", result["manifest"]),
            ("positions.json", result["positions"]),
            ("ledger.json", result["ledger"]),
            ("breaks.json", result["breaks"]),
            ("sources.json", result["sources"]),
            ("audit.json", audit),
        ):
            (temp / name).write_bytes(_json_bytes(value))
        backup: Path | None = None
        if target.exists():
            backup = target.parent / f".{target.name}.bak.{uuid.uuid4().hex}"
            os.replace(target, backup)
        try:
            os.replace(temp, target)
        except BaseException:
            if backup is not None:
                os.replace(backup, target)
            raise
        if backup is not None:
            if backup.is_dir():
                shutil.rmtree(backup)
            else:
                backup.unlink()
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise


def _failpoint(name: str) -> None:
    """Test-only crash injection. Normal runs are unaffected."""
    if os.environ.get("CLEARING_FAILPOINT") == name:
        os._exit(77)


def close(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    window = parse_window(window)
    fees = load_fees(fees_path)
    state = read_state(state_dir)
    windows = state["windows"]
    ws = windows.get(window)
    if ws is None:
        raise StateError(f"window {window} has not been ingested")
    if ws.get("fees_digest") != fees["digest"]:
        raise ConflictError("fee schedule differs from the one used at ingest")
    if ws.get("fee_account") != fees["fee_account"]:
        raise ConflictError("fee_account changed for this window")
    if not ws.get("closed"):
        _check_prior_windows_closed(windows, window)

    started = utc_now().isoformat().replace("+00:00", "Z")
    result = _compute(state, window, fees)
    finished = utc_now().isoformat().replace("+00:00", "Z")

    if ws.get("closed") and ws.get("run_id") != result["run_id"]:
        raise InternalInvariantError(
            "closed window would produce a different run_id; refusing to rewrite it"
        )

    if not ws.get("closed"):
        # Make a durable intent before the output rename. A process killed after
        # the output commit can be cleaned up by `recover` without guessing.
        ws["pending_close"] = {
            "run_id": result["run_id"],
            "out": str(Path(out_dir)),
        }
        write_state(state_dir, state)
    _write_outputs(out_dir, result, started, finished)
    _failpoint("close_after_output")
    if not ws.get("closed"):
        ws["closed"] = True
        ws["run_id"] = result["run_id"]
        ws["settled"] = result["settled"]
        ws["pending_close"] = None
        ws["sealed"] = False
        ws["reconciliation"] = None
        write_state(state_dir, state)
        _failpoint("close_after_state")
    elif ws.get("pending_close") is not None:
        ws["pending_close"] = None
        write_state(state_dir, state)
    append_audit(
        state_dir,
        {
            "ts": finished,
            "action": "close",
            "window": window,
            "run_id": result["run_id"],
            "settled_transfers": len(result["ledger"]),
            "breaks": len(result["breaks"]),
        },
    )
    return result


def _reconciliation_spec() -> Any:
    return parse_spec(
        {
            "version": 1,
            "sources": {
                "expected": {
                    "format": "csv",
                    "options": {
                        "id_column": "entry_id",
                        "inflow_column": "inflow",
                        "outflow_column": "outflow",
                        "currency_column": "currency",
                        "value_date_column": "posted_date",
                        "description_column": "memo",
                        "attribute_columns": ["reference"],
                    },
                },
                "bank": {"format": "camt", "options": {}},
            },
            "rules": [
                {
                    "id": "settlement-to-bank",
                    "left": "expected",
                    "right": "bank",
                    "kind": "one_to_one",
                    "priority": 10,
                    "amount": {"tolerance": 0, "sign": "same"},
                    "date": {"min_days": 0, "max_days": 2},
                    "references": [
                        {
                            "left": "reference",
                            "right": "description",
                            "op": "left_in_right",
                            "min_length": 8,
                        }
                    ],
                }
            ],
        }
    )


def _write_expected_bank_file(path: str | Path, positions: dict[str, Any]) -> None:
    fields = [
        "entry_id",
        "posted_date",
        "currency",
        "inflow",
        "outflow",
        "reference",
        "memo",
    ]
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for item in positions["positions"]:
            net = item["net_minor"]
            if net == 0:
                continue
            currency = item["currency"]
            participant = item["participant"]
            writer.writerow(
                {
                    "entry_id": f"EXP-{positions['window']}-{currency}-{participant}",
                    "posted_date": positions["window"],
                    "currency": currency,
                    "inflow": format_amount(net, currency) if net > 0 else "",
                    "outflow": format_amount(-net, currency) if net < 0 else "",
                    "reference": f"SETTLE-{positions['window']}-{participant}",
                    "memo": f"Settlement {positions['window']} {participant}",
                }
            )


def _reconciliation_payload(window: str, result: Any, spec: Any) -> dict[str, Any]:
    matches = [
        {
            "id": match.id,
            "rule_id": match.rule_id,
            "left_ids": list(match.left_ids),
            "right_ids": list(match.right_ids),
            "currency": match.currency,
            "difference": match.difference,
            "explanation": list(match.explanation),
        }
        for match in result.matches
    ]
    matches.sort(key=lambda item: (item["left_ids"], item["right_ids"], item["id"]))
    breaks = [
        {
            "record_id": item.record_id,
            "reason": item.reason.value,
            "detail": item.detail,
            "rule_id": item.rule_id,
            "candidate_ids": list(item.candidate_ids),
        }
        for item in result.breaks
    ]
    breaks.sort(key=lambda item: item["record_id"])
    excluded = {
        name: [{"location": item.location, "reason": item.reason} for item in items]
        for name, items in result.excluded.items()
    }
    matched = not breaks and not any(excluded.values())
    return {
        "window": window,
        "run_id": result.run.run_id,
        "spec_digest": result.run.spec_digest,
        "statement_sha256": result.run.input_digests.get("bank"),
        "expected_sha256": result.run.input_digests.get("expected"),
        "ledger_run_id": None,  # filled by the caller
        "matched": matched,
        "expected_records": len(result.records) if not result.excluded else 0,
        "matches": matches,
        "breaks": breaks,
        "excluded": excluded,
    }


def reconcile(
    *,
    state_dir: str | Path,
    window: str,
    statement_path: str | Path,
    fees_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    window = parse_window(window)
    fees = load_fees(fees_path)
    state = read_state(state_dir)
    ws = state["windows"].get(window)
    if ws is None:
        raise StateError(f"window {window} has not been ingested")
    if ws.get("fees_digest") != fees["digest"]:
        raise ConflictError("fee schedule differs from the one used at ingest")
    if ws.get("fee_account") != fees["fee_account"]:
        raise ConflictError("fee_account changed for this window")
    if not ws.get("closed"):
        raise StateError(f"window {window} must be closed before bank reconciliation")
    if ws.get("sealed"):
        raise StateError(f"window {window} is sealed; reconciliation is immutable")
    if ws.get("run_id") is None:
        raise StateError(f"window {window} has no settlement run")
    result = _compute(state, window, fees)
    if result["run_id"] != ws.get("run_id"):
        raise InternalInvariantError("window ledger changed after it was closed")

    spec = _reconciliation_spec()
    with tempfile.TemporaryDirectory(prefix="clearing-expect-") as temp_dir:
        expected_path = Path(temp_dir) / "expected_bank.csv"
        _write_expected_bank_file(expected_path, result["positions"])
        try:
            expected_source = read_source(
                "expected", expected_path, spec.sources["expected"]
            )
            bank_source = read_source(
                "bank", statement_path, spec.sources["bank"]
            )
            tieout_result = tieout_reconcile([expected_source, bank_source], spec)
        except (ConnectorError, SpecError, InvariantError, InputError) as exc:
            raise DataError(f"bank reconciliation failed: {exc}") from exc

    payload = _reconciliation_payload(window, tieout_result, spec)
    payload["ledger_run_id"] = result["run_id"]
    payload["expected_records"] = len(expected_source.records)
    target_out = Path(out_dir)
    target_out.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        target_out / "reconciliation.json",
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
    )
    ws["reconciliation"] = {
        "run_id": payload["run_id"],
        "matched": payload["matched"],
        "statement_sha256": payload["statement_sha256"],
        "spec_digest": payload["spec_digest"],
        "ledger_run_id": result["run_id"],
    }
    write_state(state_dir, state)
    append_audit(
        state_dir,
        {
            "ts": utc_now().isoformat().replace("+00:00", "Z"),
            "action": "reconcile",
            "window": window,
            "run_id": payload["run_id"],
            "matched": payload["matched"],
        },
    )
    return payload


def seal(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
) -> dict[str, Any]:
    window = parse_window(window)
    fees = load_fees(fees_path)
    state = read_state(state_dir)
    ws = state["windows"].get(window)
    if ws is None:
        raise StateError(f"window {window} has not been ingested")
    if ws.get("fees_digest") != fees["digest"]:
        raise ConflictError("fee schedule differs from the one used at ingest")
    if not ws.get("closed"):
        raise StateError(f"window {window} must be closed before sealing")
    if ws.get("sealed"):
        return {
            "window": window,
            "sealed": True,
            "run_id": ws.get("run_id"),
            "reconciliation_run_id": (ws.get("reconciliation") or {}).get("run_id"),
        }
    reconciliation = ws.get("reconciliation")
    if not isinstance(reconciliation, dict):
        raise StateError(f"window {window} has not been reconciled")
    if not reconciliation.get("matched"):
        raise StateError(f"window {window} has unresolved reconciliation breaks")
    if reconciliation.get("ledger_run_id") != ws.get("run_id"):
        raise StateError(f"window {window} reconciliation does not match the settled ledger")
    ws["sealed"] = True
    write_state(state_dir, state)
    append_audit(
        state_dir,
        {
            "ts": utc_now().isoformat().replace("+00:00", "Z"),
            "action": "seal",
            "window": window,
            "run_id": ws.get("run_id"),
            "reconciliation_run_id": reconciliation.get("run_id"),
        },
    )
    return {
        "window": window,
        "sealed": True,
        "run_id": ws.get("run_id"),
        "reconciliation_run_id": reconciliation.get("run_id"),
    }


def verify(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    window = parse_window(window)
    fees = load_fees(fees_path)
    state = read_state(state_dir)
    ws = state["windows"].get(window)
    if ws is None:
        raise StateError(f"window {window} has not been ingested")
    if ws.get("fees_digest") != fees["digest"]:
        raise ConflictError("fee schedule differs from the one used at ingest")
    if not ws.get("closed"):
        raise StateError(f"window {window} is not closed")
    result = _compute(state, window, fees)
    if result["run_id"] != ws.get("run_id"):
        raise InternalInvariantError("stored window run_id is inconsistent with state")
    target = Path(out_dir)
    expected_files = {
        "manifest.json": result["manifest"],
        "positions.json": result["positions"],
        "ledger.json": result["ledger"],
        "breaks.json": result["breaks"],
    }
    for name, value in expected_files.items():
        path = target / name
        try:
            actual = path.read_bytes()
        except OSError as exc:
            raise DataError(f"cannot read {path}: {exc}") from exc
        expected = _json_bytes(value)
        if actual != expected:
            raise DataError(f"{name} does not match the replay of the stored settlement")

    reconciliation = ws.get("reconciliation")
    recon_path = target / "reconciliation.json"
    if isinstance(reconciliation, dict):
        if not recon_path.exists():
            raise DataError("window has a reconciliation but reconciliation.json is missing")
        try:
            actual_recon = json.loads(recon_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DataError(f"cannot read reconciliation.json: {exc}") from exc
        if not isinstance(actual_recon, dict):
            raise DataError("reconciliation.json must contain a JSON object")
        if actual_recon.get("run_id") != reconciliation.get("run_id"):
            raise DataError("reconciliation.json run_id does not match state")
        if bool(actual_recon.get("matched")) != bool(reconciliation.get("matched")):
            raise DataError("reconciliation.json matched flag does not match state")
        if actual_recon.get("ledger_run_id") != result["run_id"]:
            raise DataError("reconciliation.json ledger_run_id does not match the replay")
    elif ws.get("sealed"):
        raise DataError("sealed window has no reconciliation")
    if ws.get("sealed") and not (reconciliation or {}).get("matched"):
        raise DataError("sealed window has not passed reconciliation")
    return {
        "window": window,
        "run_id": result["run_id"],
        "verified": True,
        "sealed": bool(ws.get("sealed")),
        "reconciled": isinstance(reconciliation, dict),
    }


def recover(*, state_dir: str | Path) -> dict[str, Any]:
    state = read_state(state_dir)
    directory = Path(state_dir)
    changed = False
    cleared: list[str] = []
    for window, ws in state.get("windows", {}).items():
        window_changed = False
        pending = ws.get("pending_close")
        if isinstance(pending, dict):
            out_value = pending.get("out")
            if isinstance(out_value, str):
                out_path = Path(out_value)
                for temp in out_path.parent.glob(f".{out_path.name}.out.*"):
                    if temp.is_dir():
                        shutil.rmtree(temp, ignore_errors=True)
                for backup in out_path.parent.glob(f".{out_path.name}.bak.*"):
                    if backup.is_dir():
                        shutil.rmtree(backup, ignore_errors=True)
                    elif backup.exists():
                        backup.unlink(missing_ok=True)
                for temp in out_path.parent.glob(".reconciliation.json.*.tmp"):
                    temp.unlink(missing_ok=True)
            ws["pending_close"] = None
            window_changed = True
        pending_dispatch = ws.get("pending_dispatch")
        if isinstance(pending_dispatch, dict):
            outbox_value = pending_dispatch.get("outbox")
            if isinstance(outbox_value, str):
                outbox = Path(outbox_value)
                for temp in outbox.parent.glob(f".{outbox.name}.*.tmp"):
                    temp.unlink(missing_ok=True)
            ws["pending_dispatch"] = None
            window_changed = True
        pending_upstream = ws.get("pending_upstream")
        if isinstance(pending_upstream, dict):
            out_value = pending_upstream.get("out")
            if isinstance(out_value, str):
                out_path = Path(out_value)
                for temp in out_path.parent.glob(f".{out_path.name}.*.tmp"):
                    temp.unlink(missing_ok=True)
            ws["pending_upstream"] = None
            window_changed = True
        if window_changed:
            cleared.append(window)
            changed = True
    for temp in directory.glob(".state.json.*.tmp"):
        try:
            temp.unlink()
        except OSError:
            pass
    if changed:
        write_state(state_dir, state)
        append_audit(
            state_dir,
            {
                "ts": utc_now().isoformat().replace("+00:00", "Z"),
                "action": "recover",
                "cleared": cleared,
            },
        )
    return {"cleared_pending": cleared, "state_dir": str(directory)}


def _gateway_payload(result: dict[str, Any], window: str) -> dict[str, Any]:
    positions = result["positions"]["positions"]
    postings = [
        {
            "currency": item["currency"],
            "participant": item["participant"],
            "net_minor": item["net_minor"],
        }
        for item in positions
        if item["net_minor"] != 0
    ]
    postings.sort(key=lambda item: (item["currency"], item["participant"]))
    totals = [
        {"currency": item["currency"], "net_minor": 0}
        for item in result["positions"]["currency_totals"]
    ]
    totals.sort(key=lambda item: item["currency"])
    payload = {
        "protocol": "settlement-gateway-v1",
        "batch_id": f"{window}-{result['run_id']}",
        "window": window,
        "run_id": result["run_id"],
        "currency_totals": totals,
        "postings": postings,
    }
    payload["payload_sha256"] = sha256_bytes(
        canonical_json(payload).encode("utf-8")
    )
    return payload


def _gateway_export(gateway_db: str | Path) -> dict[str, Any]:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "settlement_gateway",
            "export",
            "--db",
            str(gateway_db),
        ],
        capture_output=True,
        text=True,
        env=os.environ.copy(),
        timeout=60,
    )
    if completed.returncode != 0:
        raise DataError(
            f"gateway export failed ({completed.returncode}): {completed.stderr.strip()}"
        )
    try:
        value = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise DataError(f"gateway export returned invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise DataError("gateway export must be a JSON object")
    return value


def dispatch(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    spool: str | Path,
) -> dict[str, Any]:
    window = parse_window(window)
    fees = load_fees(fees_path)
    state = read_state(state_dir)
    ws = state["windows"].get(window)
    if ws is None:
        raise StateError(f"window {window} has not been ingested")
    if ws.get("fees_digest") != fees["digest"]:
        raise ConflictError("fee schedule differs from the one used at ingest")
    if not ws.get("closed"):
        raise StateError(f"window {window} is not closed")
    if not ws.get("sealed"):
        raise StateError(f"window {window} must be sealed before gateway dispatch")
    upstream = ws.get("upstream_check")
    if isinstance(upstream, dict) and not upstream.get("matched"):
        raise StateError(
            f"window {window} has an unmatched Mojaloop upstream check; gateway dispatch is blocked"
        )
    if ws.get("run_id") is None:
        raise StateError(f"window {window} has no settlement run")
    result = _compute(state, window, fees)
    payload = _gateway_payload(result, window)
    existing = ws.get("dispatch")
    if isinstance(existing, dict):
        if (
            existing.get("batch_id") != payload["batch_id"]
            or existing.get("payload_sha256") != payload["payload_sha256"]
        ):
            raise InternalInvariantError("stored gateway dispatch does not match the sealed run")
        return {
            "window": window,
            "run_id": result["run_id"],
            "batch_id": payload["batch_id"],
            "noop": True,
        }
    root = Path(spool)
    outbox = root / "outbox" / f"{payload['batch_id']}.json"
    outbox.parent.mkdir(parents=True, exist_ok=True)
    (root / "acks").mkdir(parents=True, exist_ok=True)
    (root / "archive").mkdir(parents=True, exist_ok=True)
    ws["pending_dispatch"] = {
        "batch_id": payload["batch_id"],
        "payload_sha256": payload["payload_sha256"],
        "spool": str(root),
        "outbox": str(outbox),
    }
    write_state(state_dir, state)
    atomic_write_text(
        outbox,
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
    )
    _failpoint("dispatch_after_outbox")
    ws["dispatch"] = {
        "batch_id": payload["batch_id"],
        "payload_sha256": payload["payload_sha256"],
        "spool": str(root),
    }
    ws["pending_dispatch"] = None
    write_state(state_dir, state)
    _failpoint("dispatch_after_state")
    append_audit(
        state_dir,
        {
            "ts": utc_now().isoformat().replace("+00:00", "Z"),
            "action": "dispatch",
            "window": window,
            "batch_id": payload["batch_id"],
            "payload_sha256": payload["payload_sha256"],
        },
    )
    return {
        "window": window,
        "run_id": result["run_id"],
        "batch_id": payload["batch_id"],
        "noop": False,
    }


def gateway_verify(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    spool: str | Path,
    gateway_db: str | Path,
) -> dict[str, Any]:
    window = parse_window(window)
    fees = load_fees(fees_path)
    state = read_state(state_dir)
    ws = state["windows"].get(window)
    if ws is None:
        raise StateError(f"window {window} has not been ingested")
    if ws.get("fees_digest") != fees["digest"]:
        raise ConflictError("fee schedule differs from the one used at ingest")
    if not ws.get("sealed"):
        raise StateError(f"window {window} is not sealed")
    dispatched = ws.get("dispatch")
    if not isinstance(dispatched, dict):
        raise StateError(f"window {window} has not been dispatched")
    result = _compute(state, window, fees)
    payload = _gateway_payload(result, window)
    if dispatched.get("batch_id") != payload["batch_id"]:
        raise DataError("stored dispatch batch_id does not match the sealed run")
    if dispatched.get("payload_sha256") != payload["payload_sha256"]:
        raise DataError("stored dispatch payload hash does not match the sealed run")
    ack_path = Path(spool) / "acks" / f"{payload['batch_id']}.json"
    try:
        ack = json.loads(ack_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataError(f"cannot read gateway acknowledgement: {exc}") from exc
    if not isinstance(ack, dict):
        raise DataError("gateway acknowledgement must be an object")
    if ack.get("status") not in {"APPLIED", "DUPLICATE"}:
        raise DataError(f"gateway acknowledgement status is {ack.get('status')!r}")
    if ack.get("batch_id") != payload["batch_id"]:
        raise DataError("gateway acknowledgement batch_id does not match")
    if ack.get("payload_sha256") != payload["payload_sha256"]:
        raise DataError("gateway acknowledgement payload hash does not match")
    exported = _gateway_export(gateway_db)
    batches = exported.get("batches")
    accounts = exported.get("accounts")
    if not isinstance(batches, list) or not isinstance(accounts, list):
        raise DataError("gateway export is missing batches or accounts")
    matches = [item for item in batches if isinstance(item, dict) and item.get("batch_id") == payload["batch_id"]]
    if len(matches) != 1:
        raise DataError("gateway batch is missing or duplicated")
    batch = matches[0]
    if batch.get("status") != "APPLIED":
        raise DataError("gateway batch is not applied")
    if batch.get("payload_sha256") != payload["payload_sha256"]:
        raise DataError("gateway batch payload hash does not match")
    if batch.get("window") != window or batch.get("run_id") != result["run_id"]:
        raise DataError("gateway batch window/run does not match")
    if batch.get("postings") != payload["postings"]:
        raise DataError("gateway batch postings do not match the sealed net positions")
    if batch.get("currency_totals") != payload["currency_totals"]:
        raise DataError("gateway batch currency totals do not match")
    if ack.get("applied_at") != batch.get("applied_at"):
        raise DataError("gateway acknowledgement applied_at does not match the ledger")
    expected_balances: dict[tuple[str, str], int] = defaultdict(int)
    for item in batches:
        if not isinstance(item, dict):
            raise DataError("gateway export contains a malformed batch")
        for posting in item.get("postings", []):
            if not isinstance(posting, dict):
                raise DataError("gateway export contains a malformed posting")
            expected_balances[
                (str(posting.get("currency")), str(posting.get("participant")))
            ] += int(posting.get("net_minor", 0))
    actual_balances: dict[tuple[str, str], int] = {}
    for item in accounts:
        if not isinstance(item, dict):
            raise DataError("gateway export contains a malformed account")
        key = (str(item.get("currency")), str(item.get("participant")))
        if key in actual_balances:
            raise DataError("gateway export contains duplicate account rows")
        actual_balances[key] = int(item.get("net_minor", 0))
    if actual_balances != dict(expected_balances):
        raise DataError("gateway account balances do not equal the aggregate of applied batches")
    return {
        "window": window,
        "run_id": result["run_id"],
        "batch_id": payload["batch_id"],
        "verified": True,
    }


MOJALOOP_COMMIT = "60ecdc261223cbb38d9c2e41dae9cd78488c7acf"


def _mojaloop_expected_positions(result: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(
        [
            {
                "currency": item["currency"],
                "participant": item["participant"],
                "net_minor": item["net_minor"],
            }
            for item in result["positions"]["positions"]
            if item["net_minor"] != 0
        ],
        key=lambda item: (item["currency"], item["participant"]),
    )


def mojaloop_check(
    *,
    state_dir: str | Path,
    window: str,
    fees_path: str | Path,
    snapshot_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    window = parse_window(window)
    fees = load_fees(fees_path)
    state = read_state(state_dir)
    ws = state["windows"].get(window)
    if ws is None:
        raise StateError(f"window {window} has not been ingested")
    if ws.get("fees_digest") != fees["digest"]:
        raise ConflictError("fee schedule differs from the one used at ingest")
    if not ws.get("closed"):
        raise StateError(f"window {window} is not closed")
    if not ws.get("sealed"):
        raise StateError(f"window {window} must be sealed before the Mojaloop check")
    if ws.get("run_id") is None:
        raise StateError(f"window {window} has no settlement run")
    result = _compute(state, window, fees)
    snapshot_file = Path(snapshot_path)
    try:
        raw = snapshot_file.read_bytes()
        snapshot = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataError(f"cannot read Mojaloop snapshot {snapshot_file}: {exc}") from exc
    if not isinstance(snapshot, dict):
        raise DataError("Mojaloop snapshot must be a JSON object")
    if snapshot.get("protocol") != "mojaloop-window-content-v1":
        raise DataError("unsupported Mojaloop snapshot protocol")
    if snapshot.get("window") != window:
        raise DataError("Mojaloop snapshot window does not match")
    upstream = snapshot.get("upstream")
    if not isinstance(upstream, dict):
        raise DataError("Mojaloop snapshot must identify its upstream source")
    if upstream.get("project") != "mojaloop/central-settlement":
        raise DataError("Mojaloop snapshot upstream project does not match")
    if upstream.get("commit") != MOJALOOP_COMMIT:
        raise DataError("Mojaloop snapshot upstream commit does not match the pinned source")
    no_row = snapshot.get("aggregation_returned_no_row")
    if not isinstance(no_row, bool):
        raise DataError("aggregation_returned_no_row must be a boolean")
    raw_positions = snapshot.get("positions")
    if not isinstance(raw_positions, list):
        raise DataError("Mojaloop snapshot positions must be a list")
    actual_positions: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in raw_positions:
        if not isinstance(item, dict):
            raise DataError("Mojaloop snapshot contains a malformed position")
        currency = item.get("currency")
        participant = item.get("participant")
        amount = item.get("net_minor")
        if not isinstance(currency, str) or not currency:
            raise DataError("Mojaloop snapshot currency must be a string")
        if not isinstance(participant, str) or not participant:
            raise DataError("Mojaloop snapshot participant must be a string")
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise DataError("Mojaloop snapshot net_minor must be an integer")
        key = (currency, participant)
        if key in seen:
            raise DataError("Mojaloop snapshot contains a duplicate participant")
        seen.add(key)
        if amount != 0:
            actual_positions.append(
                {"currency": currency, "participant": participant, "net_minor": amount}
            )
    actual_positions.sort(key=lambda item: (item["currency"], item["participant"]))
    expected_positions = _mojaloop_expected_positions(result)
    totals: dict[str, int] = defaultdict(int)
    for item in actual_positions:
        totals[item["currency"]] += item["net_minor"]
    total_guard = "no_row" if no_row else (
        "pass" if all(value == 0 for value in totals.values()) else "fail"
    )
    expected_keys = {
        (item["currency"], item["participant"], item["net_minor"])
        for item in expected_positions
    }
    actual_keys = {
        (item["currency"], item["participant"], item["net_minor"])
        for item in actual_positions
    }
    missing = sorted(
        [list(item) for item in expected_keys - actual_keys]
    )
    extra = sorted([list(item) for item in actual_keys - expected_keys])
    participant_complete = not missing and not extra
    matched = total_guard == "pass" and participant_complete
    payload = {
        "window": window,
        "run_id": result["run_id"],
        "snapshot_sha256": sha256_bytes(raw),
        "upstream": {
            "project": upstream.get("project"),
            "version": upstream.get("version"),
            "commit": upstream.get("commit"),
            "source_file": upstream.get("source_file"),
            "source_lines": upstream.get("source_lines"),
            "test_file": upstream.get("test_file"),
            "test_name": upstream.get("test_name"),
            "test_line": upstream.get("test_line"),
            "mock_balanced": upstream.get("mock_balanced"),
        },
        "aggregation_returned_no_row": no_row,
        "total_guard": total_guard,
        "currency_totals": [
            {"currency": currency, "net_minor": amount}
            for currency, amount in sorted(totals.items())
        ],
        "expected_count": len(expected_positions),
        "actual_count": len(actual_positions),
        "participant_complete": participant_complete,
        "missing": missing,
        "extra": extra,
        "matched": matched,
    }
    target = Path(out_dir) / "upstream_check.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "snapshot_sha256": payload["snapshot_sha256"],
        "total_guard": total_guard,
        "participant_complete": participant_complete,
        "matched": matched,
        "out": str(target),
    }
    ws["pending_upstream"] = record
    write_state(state_dir, state)
    atomic_write_text(
        target,
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
    )
    _failpoint("mojaloop_after_output")
    ws["upstream_check"] = record
    ws["pending_upstream"] = None
    write_state(state_dir, state)
    _failpoint("mojaloop_after_state")
    append_audit(
        state_dir,
        {
            "ts": utc_now().isoformat().replace("+00:00", "Z"),
            "action": "mojaloop-check",
            "window": window,
            "snapshot_sha256": payload["snapshot_sha256"],
            "matched": matched,
            "total_guard": total_guard,
        },
    )
    return {
        "window": window,
        "run_id": result["run_id"],
        "matched": matched,
        "total_guard": total_guard,
        "participant_complete": participant_complete,
        "snapshot_sha256": payload["snapshot_sha256"],
    }


LEGACY_CORE_FIELDS = (
    "closed",
    "fee_account",
    "fees_digest",
    "files",
    "transfers",
    "positions",
    "run_id",
    "settled",
)


def _migrate_window(value: dict[str, Any]) -> dict[str, Any]:
    migrated = dict(value)
    migrated.setdefault("sealed", False)
    migrated.setdefault("reconciliation", None)
    migrated.setdefault("pending_close", None)
    migrated.setdefault("dispatch", None)
    migrated.setdefault("pending_dispatch", None)
    migrated.setdefault("upstream_check", None)
    migrated.setdefault("pending_upstream", None)
    return migrated


def _legacy_core(window: dict[str, Any]) -> dict[str, Any]:
    return {field: window.get(field) for field in LEGACY_CORE_FIELDS}


def migrate(
    *,
    legacy_state_path: str | Path,
    state_dir: str | Path,
    incremental: bool = False,
) -> dict[str, Any]:
    source = Path(legacy_state_path)
    legacy = read_legacy_state(source)
    try:
        legacy_sha = sha256_bytes(source.read_bytes())
    except OSError as exc:
        raise DataError(f"cannot read legacy state {source}: {exc}") from exc
    directory = Path(state_dir)
    target = directory / STATE_FILE
    if target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DataError(f"cannot read target state {target}: {exc}") from exc
        if not isinstance(existing, dict):
            raise DataError(f"target state {target} must be an object")
        if existing.get("schema") == STATE_SCHEMA:
            migration = existing.get("migration")
            if (
                isinstance(migration, dict)
                and migration.get("legacy_sha256") == legacy_sha
            ):
                return {
                    "window": None,
                    "run_id": None,
                    "noop": True,
                    "migrated_windows": len(existing.get("windows", {})),
                    "added_windows": [],
                    "incremental": incremental,
                }
            if not incremental:
                raise ConflictError("target state already exists and was not migrated from this source")
            windows = dict(existing.get("windows", {}))
            added: list[str] = []
            for window, value in legacy.get("windows", {}).items():
                if not isinstance(window, str) or not isinstance(value, dict):
                    raise DataError(f"invalid legacy window {window!r}")
                migrated = _migrate_window(value)
                if window in windows:
                    if _legacy_core(windows[window]) != _legacy_core(migrated):
                        raise ConflictError(
                            f"incremental legacy window {window} conflicts with live state"
                        )
                else:
                    windows[window] = migrated
                    added.append(window)
            snapshots = list(migration.get("legacy_snapshots", [])) if isinstance(migration, dict) else []
            if legacy_sha not in snapshots:
                snapshots.append(legacy_sha)
            updated = dict(existing)
            updated["windows"] = windows
            previous = migration if isinstance(migration, dict) else {}
            updated["migration"] = {
                **previous,
                "from_schema": previous.get("from_schema", LEGACY_STATE_SCHEMA),
                "legacy_sha256": legacy_sha,
                "legacy_snapshots": snapshots,
                "updated_at": utc_now().isoformat().replace("+00:00", "Z"),
                "incremental": True,
            }
            write_state(state_dir, updated)
            _failpoint("migrate_after_state")
            append_audit(
                state_dir,
                {
                    "ts": utc_now().isoformat().replace("+00:00", "Z"),
                    "action": "migrate-incremental",
                    "window": None,
                    "legacy_sha256": legacy_sha,
                    "added_windows": sorted(added),
                },
            )
            return {
                "window": None,
                "run_id": None,
                "noop": not added,
                "migrated_windows": len(windows),
                "added_windows": sorted(added),
                "incremental": True,
            }
        raise ConflictError("target state already exists with a different schema")
    windows: dict[str, Any] = {}
    for window, value in legacy.get("windows", {}).items():
        if not isinstance(window, str) or not isinstance(value, dict):
            raise DataError(f"invalid legacy window {window!r}")
        windows[window] = _migrate_window(value)
    migrated_state = {
        "schema": STATE_SCHEMA,
        "windows": windows,
        "migration": {
            "from_schema": LEGACY_STATE_SCHEMA,
            "legacy_sha256": legacy_sha,
            "legacy_snapshots": [legacy_sha],
            "migrated_at": utc_now().isoformat().replace("+00:00", "Z"),
        },
    }
    write_state(state_dir, migrated_state)
    _failpoint("migrate_after_state")
    append_audit(
        state_dir,
        {
            "ts": utc_now().isoformat().replace("+00:00", "Z"),
            "action": "migrate",
            "window": None,
            "legacy_sha256": legacy_sha,
            "windows": sorted(windows),
        },
    )
    return {
        "window": None,
        "run_id": None,
        "noop": False,
        "migrated_windows": len(windows),
        "added_windows": sorted(windows),
        "incremental": incremental,
    }
