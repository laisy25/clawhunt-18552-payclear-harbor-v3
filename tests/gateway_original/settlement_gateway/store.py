"""SQLite ledger and spool handling for the settlement gateway."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROTOCOL = "settlement-gateway-v1"
PAYLOAD_FIELDS = (
    "protocol",
    "batch_id",
    "window",
    "run_id",
    "currency_totals",
    "postings",
)


class GatewayError(Exception):
    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def payload_sha256(batch: dict[str, Any]) -> str:
    payload = {field: batch[field] for field in PAYLOAD_FIELDS}
    return hashlib.sha256(canonical(payload)).hexdigest()


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temp, path)
    except BaseException:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def connect(db: str | Path, readonly: bool = False) -> sqlite3.Connection:
    path = Path(db)
    if readonly:
        if not path.exists():
            raise GatewayError(f"gateway database not found: {path}")
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def init_db(db: str | Path) -> None:
    connection = connect(db)
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS batches (
                batch_id TEXT PRIMARY KEY,
                payload_sha256 TEXT NOT NULL,
                window TEXT NOT NULL,
                run_id TEXT NOT NULL,
                status TEXT NOT NULL,
                applied_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS accounts (
                currency TEXT NOT NULL,
                participant TEXT NOT NULL,
                net_minor INTEGER NOT NULL,
                PRIMARY KEY (currency, participant)
            );
            """
        )
        connection.commit()
    finally:
        connection.close()


def failpoint(name: str) -> None:
    if os.environ.get("GATEWAY_FAILPOINT") == name:
        os._exit(77)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_batch(batch: Any) -> tuple[dict[str, Any], str]:
    if not isinstance(batch, dict):
        raise GatewayError("instruction must be a JSON object")
    if batch.get("protocol") != PROTOCOL:
        raise GatewayError(f"unsupported protocol: {batch.get('protocol')!r}")
    for field in ("batch_id", "window", "run_id"):
        if not isinstance(batch.get(field), str) or not batch[field]:
            raise GatewayError(f"{field} must be a non-empty string")
    batch_id = batch["batch_id"]
    if batch_id in {".", ".."} or any(sep in batch_id for sep in ("/", "\\")):
        raise GatewayError("batch_id must be a single safe path component")
    currency_totals = batch.get("currency_totals")
    postings = batch.get("postings")
    if not isinstance(currency_totals, list) or not isinstance(postings, list):
        raise GatewayError("currency_totals and postings must be lists")
    currencies: list[str] = []
    for item in currency_totals:
        if not isinstance(item, dict) or not isinstance(item.get("currency"), str):
            raise GatewayError("invalid currency_totals entry")
        if not _is_int(item.get("net_minor")):
            raise GatewayError("currency total must be an integer")
        if item["net_minor"] != 0:
            raise GatewayError("each currency total must be exactly zero")
        currencies.append(item["currency"])
    if currencies != sorted(set(currencies)):
        raise GatewayError("currency_totals must be sorted and unique")
    seen: set[tuple[str, str]] = set()
    sums: dict[str, int] = {currency: 0 for currency in currencies}
    previous: tuple[str, str] | None = None
    for item in postings:
        if not isinstance(item, dict):
            raise GatewayError("invalid posting")
        currency = item.get("currency")
        participant = item.get("participant")
        amount = item.get("net_minor")
        if not isinstance(currency, str) or not isinstance(participant, str) or not participant:
            raise GatewayError("posting currency/participant must be strings")
        if not _is_int(amount):
            raise GatewayError("posting net_minor must be an integer")
        key = (currency, participant)
        if key in seen:
            raise GatewayError("duplicate posting key")
        if previous is not None and key < previous:
            raise GatewayError("postings must be sorted by currency and participant")
        previous = key
        seen.add(key)
        if currency not in sums:
            raise GatewayError("posting currency has no currency total")
        sums[currency] += amount
    if any(sums.get(currency) != 0 for currency in currencies):
        raise GatewayError("postings do not sum to the declared zero currency totals")
    declared = batch.get("payload_sha256")
    computed = payload_sha256(batch)
    if declared != computed:
        raise GatewayError("payload_sha256 does not match the instruction payload")
    return batch, computed


def apply_batch(connection: sqlite3.Connection, batch: dict[str, Any], digest: str) -> tuple[str, str | None]:
    with connection:
        row = connection.execute(
            "SELECT payload_sha256, applied_at FROM batches WHERE batch_id = ?",
            (batch["batch_id"],),
        ).fetchone()
        if row is not None:
            if row["payload_sha256"] != digest:
                return "REJECTED", "batch_id already exists with a different payload"
            return "DUPLICATE", row["applied_at"]
        applied_at = utc_now()
        connection.execute(
            "INSERT INTO batches (batch_id, payload_sha256, window, run_id, status, applied_at, payload_json) "
            "VALUES (?, ?, ?, ?, 'APPLIED', ?, ?)",
            (
                batch["batch_id"],
                digest,
                batch["window"],
                batch["run_id"],
                applied_at,
                canonical(batch).decode("utf-8"),
            ),
        )
        for item in batch["postings"]:
            connection.execute(
                "INSERT INTO accounts (currency, participant, net_minor) VALUES (?, ?, ?) "
                "ON CONFLICT(currency, participant) DO UPDATE SET net_minor = net_minor + excluded.net_minor",
                (item["currency"], item["participant"], item["net_minor"]),
            )
        connection.execute(
            "UPDATE accounts SET net_minor = 0 WHERE net_minor = 0"
        )
        return "APPLIED", applied_at


def _ack_path(spool: Path, batch_id: str) -> Path:
    return spool / "acks" / f"{batch_id}.json"


def _write_ack(spool: Path, batch_id: str, ack: dict[str, Any]) -> None:
    atomic_write_text(
        _ack_path(spool, batch_id),
        json.dumps(ack, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
    )


def run_once(db: str | Path, spool: str | Path) -> list[dict[str, Any]]:
    spool_path = Path(spool)
    outbox = spool_path / "outbox"
    outbox.mkdir(parents=True, exist_ok=True)
    (spool_path / "acks").mkdir(parents=True, exist_ok=True)
    (spool_path / "archive").mkdir(parents=True, exist_ok=True)
    connection = connect(db)
    results: list[dict[str, Any]] = []
    try:
        for path in sorted(outbox.glob("*.json")):
            raw = path.read_text(encoding="utf-8")
            try:
                instruction = json.loads(raw)
            except json.JSONDecodeError as exc:
                batch_id = f"rejected-{path.stem}"
                ack = {
                    "protocol": PROTOCOL,
                    "batch_id": batch_id,
                    "window": None,
                    "run_id": None,
                    "payload_sha256": None,
                    "status": "REJECTED",
                    "applied_at": None,
                    "reason": f"invalid JSON: {exc}",
                }
                _write_ack(spool_path, batch_id, ack)
                results.append(ack)
                path.replace(spool_path / "archive" / path.name)
                continue
            try:
                batch, digest = validate_batch(instruction)
            except GatewayError as exc:
                raw_batch_id = instruction.get("batch_id") if isinstance(instruction, dict) else None
                batch_id = raw_batch_id if isinstance(raw_batch_id, str) and raw_batch_id and "/" not in raw_batch_id and "\\" not in raw_batch_id else f"rejected-{path.stem}"
                ack = {
                    "protocol": PROTOCOL,
                    "batch_id": batch_id,
                    "window": instruction.get("window") if isinstance(instruction, dict) else None,
                    "run_id": instruction.get("run_id") if isinstance(instruction, dict) else None,
                    "payload_sha256": instruction.get("payload_sha256") if isinstance(instruction, dict) else None,
                    "status": "REJECTED",
                    "applied_at": None,
                    "reason": str(exc),
                }
                _write_ack(spool_path, batch_id, ack)
                results.append(ack)
                path.replace(spool_path / "archive" / path.name)
                continue
            status, applied_at = apply_batch(connection, batch, digest)
            if status == "APPLIED":
                failpoint("after_ledger_before_ack")
            ack = {
                "protocol": PROTOCOL,
                "batch_id": batch["batch_id"],
                "window": batch["window"],
                "run_id": batch["run_id"],
                "payload_sha256": digest,
                "status": status,
                "applied_at": applied_at,
                "reason": None if status != "REJECTED" else "batch_id already exists with a different payload",
            }
            _write_ack(spool_path, batch["batch_id"], ack)
            results.append(ack)
            failpoint("after_ack_before_cleanup")
            path.replace(spool_path / "archive" / path.name)
        return results
    finally:
        connection.close()


def export_db(db: str | Path) -> dict[str, Any]:
    connection = connect(db, readonly=True)
    try:
        batches = []
        for row in connection.execute(
            "SELECT batch_id, payload_sha256, window, run_id, status, applied_at, payload_json "
            "FROM batches ORDER BY batch_id"
        ):
            payload = json.loads(row["payload_json"])
            batches.append(
                {
                    "batch_id": row["batch_id"],
                    "payload_sha256": row["payload_sha256"],
                    "window": row["window"],
                    "run_id": row["run_id"],
                    "status": row["status"],
                    "applied_at": row["applied_at"],
                    "protocol": payload.get("protocol"),
                    "currency_totals": payload.get("currency_totals", []),
                    "postings": payload.get("postings", []),
                }
            )
        accounts = [
            {
                "currency": row["currency"],
                "participant": row["participant"],
                "net_minor": row["net_minor"],
            }
            for row in connection.execute(
                "SELECT currency, participant, net_minor FROM accounts "
                "ORDER BY currency, participant"
            )
        ]
        return {"protocol": PROTOCOL, "batches": batches, "accounts": accounts}
    finally:
        connection.close()
