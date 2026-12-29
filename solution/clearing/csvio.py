"""Strict CSV readers for clearing transfers and participant positions."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from tieout.errors import MoneyError
from tieout.money import normalize_currency, parse_amount

from .config import parse_occurred_at, parse_window, window_cutoff_utc
from .errors import DataError

TRANSFER_FIELDS = [
    "window",
    "transfer_id",
    "revision",
    "currency",
    "gross",
    "payer",
    "payee",
    "occurred_at",
]
POSITION_FIELDS = [
    "window",
    "transfer_id",
    "revision",
    "currency",
    "role",
    "participant",
    "amount",
]


def _read_rows(path: str | Path, expected: list[str]) -> tuple[list[dict[str, str]], int]:
    file_path = Path(path)
    try:
        handle = file_path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise DataError(f"cannot read {file_path}: {exc}") from exc
    with handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration as exc:
            raise DataError(f"{file_path}: empty CSV") from exc
        except csv.Error as exc:
            raise DataError(f"{file_path}: malformed CSV header: {exc}") from exc
        header = [item.strip() for item in header]
        if len(header) != len(set(header)):
            raise DataError(f"{file_path}: duplicate CSV columns")
        if len(header) != len(expected) or set(header) != set(expected):
            raise DataError(
                f"{file_path}: expected columns {expected}, found {header}"
            )
        rows: list[dict[str, str]] = []
        raw_count = 0
        while True:
            try:
                record = next(reader)
            except StopIteration:
                break
            except csv.Error as exc:
                raise DataError(f"{file_path}: malformed CSV near line {reader.line_num}: {exc}") from exc
            if not record or all(not cell.strip() for cell in record):
                continue
            raw_count += 1
            if len(record) != len(header):
                raise DataError(
                    f"{file_path}: row {reader.line_num} has {len(record)} fields; expected {len(header)}"
                )
            rows.append(
                {
                    field: (record[index].strip() if index < len(record) else "")
                    for index, field in enumerate(header)
                }
            )
    return rows, raw_count


def _revision(text: str, where: str) -> int:
    if not text.isdigit():
        raise DataError(f"{where}: revision must be a positive integer")
    value = int(text)
    if value < 1:
        raise DataError(f"{where}: revision must be a positive integer")
    return value


def _amount(text: str, currency: str, where: str) -> int:
    try:
        return parse_amount(text, currency)
    except MoneyError as exc:
        raise DataError(f"{where}: {exc}") from exc


def read_transfers(path: str | Path, window: str, cutoff_utc: str) -> tuple[list[dict[str, Any]], int]:
    expected_window = parse_window(window)
    cutoff = window_cutoff_utc(expected_window, cutoff_utc)
    raw_rows, raw_count = _read_rows(path, TRANSFER_FIELDS)
    parsed: dict[tuple[str, int], dict[str, Any]] = {}
    for index, row in enumerate(raw_rows, start=2):
        where = f"{Path(path).name}: data row {index}"
        if row["window"] != expected_window:
            raise DataError(f"{where}: window {row['window']!r} does not match {expected_window!r}")
        transfer_id = row["transfer_id"]
        if not transfer_id:
            raise DataError(f"{where}: transfer_id is empty")
        revision = _revision(row["revision"], where)
        try:
            currency = normalize_currency(row["currency"])
        except MoneyError as exc:
            raise DataError(f"{where}: {exc}") from exc
        gross = _amount(row["gross"], currency, where)
        if gross < 0:
            raise DataError(f"{where}: gross must be non-negative")
        payer = row["payer"]
        payee = row["payee"]
        if not payer or not payee:
            raise DataError(f"{where}: payer and payee are required")
        occurred = parse_occurred_at(row["occurred_at"])
        if occurred > cutoff:
            raise DataError(
                f"{where}: occurred_at {row['occurred_at']!r} is after window cutoff {cutoff_utc}"
            )
        normalized = {
            "window": expected_window,
            "transfer_id": transfer_id,
            "revision": revision,
            "currency": currency,
            "gross_minor": gross,
            "payer": payer,
            "payee": payee,
            "occurred_at": occurred.isoformat(timespec="microseconds").replace("+00:00", "Z"),
        }
        key = (transfer_id, revision)
        existing = parsed.get(key)
        if existing is not None:
            if existing != normalized:
                raise DataError(
                    f"{where}: conflicting rows for transfer_id={transfer_id!r} revision={revision}"
                )
            continue
        parsed[key] = normalized
    return list(parsed.values()), raw_count


def read_positions(path: str | Path, window: str) -> tuple[list[dict[str, Any]], int]:
    expected_window = parse_window(window)
    raw_rows, raw_count = _read_rows(path, POSITION_FIELDS)
    parsed: dict[tuple[str, int, str], dict[str, Any]] = {}
    for index, row in enumerate(raw_rows, start=2):
        where = f"{Path(path).name}: data row {index}"
        if row["window"] != expected_window:
            raise DataError(f"{where}: window {row['window']!r} does not match {expected_window!r}")
        transfer_id = row["transfer_id"]
        if not transfer_id:
            raise DataError(f"{where}: transfer_id is empty")
        revision = _revision(row["revision"], where)
        try:
            currency = normalize_currency(row["currency"])
        except MoneyError as exc:
            raise DataError(f"{where}: {exc}") from exc
        role = row["role"]
        if role not in {"PAYER", "PAYEE"}:
            raise DataError(f"{where}: role must be PAYER or PAYEE")
        participant = row["participant"]
        if not participant:
            raise DataError(f"{where}: participant is empty")
        amount = _amount(row["amount"], currency, where)
        if role == "PAYER" and amount > 0:
            raise DataError(f"{where}: PAYER amount must be non-positive")
        if role == "PAYEE" and amount < 0:
            raise DataError(f"{where}: PAYEE amount must be non-negative")
        normalized = {
            "window": expected_window,
            "transfer_id": transfer_id,
            "revision": revision,
            "currency": currency,
            "role": role,
            "participant": participant,
            "amount_minor": amount,
        }
        key = (transfer_id, revision, role)
        existing = parsed.get(key)
        if existing is not None:
            if existing != normalized:
                raise DataError(
                    f"{where}: conflicting rows for transfer_id={transfer_id!r} "
                    f"revision={revision} role={role}"
                )
            continue
        parsed[key] = normalized
    return list(parsed.values()), raw_count
