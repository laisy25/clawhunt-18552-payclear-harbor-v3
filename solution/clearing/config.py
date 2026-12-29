"""Fee-schedule loading, cutoff helpers and exact fee arithmetic."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any

import yaml
from tieout.errors import MoneyError
from tieout.money import normalize_currency

from .errors import DataError

WINDOW_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ALLOWED_TOP = {"version", "cutoff_utc", "fee_account", "currencies"}
ALLOWED_RULE = {"rate_bps", "fixed_minor", "min_minor", "max_minor"}


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_window(text: str) -> str:
    if not WINDOW_RE.fullmatch(text):
        raise DataError(f"invalid window {text!r}: expected YYYY-MM-DD")
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise DataError(f"invalid window {text!r}: {exc}") from exc
    return text


def _require_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DataError(f"{label} must be an integer")
    return value


def _normalize_cutoff(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise DataError("cutoff_utc must be a non-empty string")
    try:
        parsed = time.fromisoformat(value)
    except ValueError as exc:
        raise DataError(f"invalid cutoff_utc {value!r}: {exc}") from exc
    if parsed.tzinfo is not None:
        raise DataError("cutoff_utc must be a local time of day without a timezone")
    if parsed.microsecond:
        raise DataError("cutoff_utc must not contain fractional seconds")
    return parsed.replace(microsecond=0).isoformat(timespec="seconds")


def window_cutoff_utc(window: str, cutoff: str) -> datetime:
    day = date.fromisoformat(parse_window(window))
    clock = time.fromisoformat(cutoff)
    return datetime.combine(day, clock, tzinfo=timezone.utc)


def parse_occurred_at(text: str) -> datetime:
    if not isinstance(text, str) or not text.strip():
        raise DataError("occurred_at must be a non-empty ISO-8601 timestamp")
    value = text.strip()
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DataError(f"invalid occurred_at {text!r}: {exc}") from exc
    if parsed.tzinfo is None:
        raise DataError(f"occurred_at {text!r} must include a timezone")
    return parsed.astimezone(timezone.utc)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def load_fees(path: str | Path) -> dict[str, Any]:
    fee_path = Path(path)
    try:
        raw = fee_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DataError(f"cannot read fee schedule {fee_path}: {exc}") from exc
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise DataError(f"invalid YAML in fee schedule {fee_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise DataError("fee schedule must be a mapping")
    unknown = set(data) - ALLOWED_TOP
    if unknown:
        raise DataError(f"unknown fee-schedule keys: {sorted(unknown)}")
    missing = ALLOWED_TOP - set(data)
    if missing:
        raise DataError(f"missing fee-schedule keys: {sorted(missing)}")
    version = _require_int(data["version"], "version")
    if version != 1:
        raise DataError(f"unsupported fee-schedule version {version}")
    cutoff = _normalize_cutoff(data["cutoff_utc"])
    fee_account = data["fee_account"]
    if not isinstance(fee_account, str) or not fee_account.strip():
        raise DataError("fee_account must be a non-empty string")
    currencies = data["currencies"]
    if not isinstance(currencies, dict) or not currencies:
        raise DataError("currencies must be a non-empty mapping")

    normalized_currencies: dict[str, dict[str, Any]] = {}
    for code, rule in currencies.items():
        if not isinstance(code, str):
            raise DataError("currency codes must be strings")
        try:
            currency = normalize_currency(code)
        except MoneyError as exc:
            raise DataError(str(exc)) from exc
        if currency in normalized_currencies:
            raise DataError(f"duplicate currency {currency} after normalization")
        if not isinstance(rule, dict):
            raise DataError(f"fee rule for {currency} must be a mapping")
        extra = set(rule) - ALLOWED_RULE
        if extra:
            raise DataError(f"unknown fee-rule keys for {currency}: {sorted(extra)}")
        absent = ALLOWED_RULE - set(rule)
        if absent:
            raise DataError(f"missing fee-rule keys for {currency}: {sorted(absent)}")
        rate_bps = _require_int(rule["rate_bps"], f"{currency}.rate_bps")
        fixed = _require_int(rule["fixed_minor"], f"{currency}.fixed_minor")
        minimum = _require_int(rule["min_minor"], f"{currency}.min_minor")
        maximum = rule["max_minor"]
        if maximum is not None:
            maximum = _require_int(maximum, f"{currency}.max_minor")
        if rate_bps < 0 or fixed < 0 or minimum < 0:
            raise DataError(f"{currency} fee fields must be non-negative")
        if maximum is not None and maximum < minimum:
            raise DataError(f"{currency}.max_minor must be >= min_minor")
        normalized_currencies[currency] = {
            "rate_bps": rate_bps,
            "fixed_minor": fixed,
            "min_minor": minimum,
            "max_minor": maximum,
        }

    canonical = {
        "version": version,
        "cutoff_utc": cutoff,
        "fee_account": fee_account.strip(),
        "currencies": normalized_currencies,
    }
    return {
        **canonical,
        "digest": sha256_text(canonical_json(canonical)),
    }


def fee_for(gross_minor: int, rule: dict[str, Any]) -> int:
    if gross_minor < 0:
        raise DataError("gross_minor must be non-negative")
    if gross_minor == 0:
        return 0
    numerator = gross_minor * int(rule["rate_bps"])
    quotient, remainder = divmod(numerator, 10_000)
    twice = remainder * 2
    if twice > 10_000 or (twice == 10_000 and quotient % 2 == 1):
        quotient += 1
    fee = int(rule["fixed_minor"]) + quotient
    fee = max(int(rule["min_minor"]), fee)
    maximum = rule["max_minor"]
    if maximum is not None:
        fee = min(int(maximum), fee)
    return fee
