"""Atomic JSON state and append-only audit log handling."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .errors import DataError

STATE_SCHEMA = "clearing-state-v2"
LEGACY_STATE_SCHEMA = "clearing-state-v1"
STATE_FILE = "state.json"
AUDIT_FILE = "audit.jsonl"


def default_state() -> dict[str, Any]:
    return {"schema": STATE_SCHEMA, "windows": {}}


def read_state(state_dir: str | Path) -> dict[str, Any]:
    directory = Path(state_dir)
    path = directory / STATE_FILE
    if not path.exists():
        return default_state()
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataError(f"cannot read state {path}: {exc}") from exc
    if not isinstance(value, dict) or value.get("schema") != STATE_SCHEMA:
        raise DataError(f"unrecognized state schema in {path}")
    windows = value.get("windows")
    if not isinstance(windows, dict):
        raise DataError(f"invalid windows mapping in {path}")
    return value


def read_legacy_state(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        value = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataError(f"cannot read legacy state {source}: {exc}") from exc
    if not isinstance(value, dict) or value.get("schema") != LEGACY_STATE_SCHEMA:
        raise DataError(f"unrecognized legacy state schema in {source}")
    windows = value.get("windows")
    if not isinstance(windows, dict):
        raise DataError(f"invalid windows mapping in {source}")
    return value


def atomic_write_text(path: str | Path, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_path, target)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def write_state(state_dir: str | Path, state: dict[str, Any]) -> None:
    directory = Path(state_dir)
    directory.mkdir(parents=True, exist_ok=True)
    text = json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    atomic_write_text(directory / STATE_FILE, text)


def append_audit(state_dir: str | Path, record: dict[str, Any]) -> None:
    directory = Path(state_dir)
    directory.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with (directory / AUDIT_FILE).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")


def new_window(fees_digest: str, fee_account: str) -> dict[str, Any]:
    return {
        "fees_digest": fees_digest,
        "fee_account": fee_account,
        "files": [],
        "transfers": [],
        "positions": [],
        "closed": False,
        "run_id": None,
        "settled": {},
        "sealed": False,
        "reconciliation": None,
        "pending_close": None,
        "dispatch": None,
        "pending_dispatch": None,
        "upstream_check": None,
        "pending_upstream": None,
    }
