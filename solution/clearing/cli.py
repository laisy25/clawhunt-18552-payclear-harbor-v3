"""Command-line entry point for the clearing prototype."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from . import __version__
from .engine import close, dispatch, gateway_verify, ingest, migrate, mojaloop_check, reconcile, recover, seal, verify
from .errors import ClearingError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clearing",
        description="Exact-money payment-clearing, reconciliation and audit pipeline.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser(
        "ingest", help="validate and stage transfers and positions for a window"
    )
    ingest_parser.add_argument("--state", required=True)
    ingest_parser.add_argument("--window", required=True)
    ingest_parser.add_argument("--transfers", required=True)
    ingest_parser.add_argument("--positions", required=True)
    ingest_parser.add_argument("--fees", required=True)

    close_parser = subparsers.add_parser(
        "close", help="validate a window, settle it and write its outputs"
    )
    close_parser.add_argument("--state", required=True)
    close_parser.add_argument("--window", required=True)
    close_parser.add_argument("--fees", required=True)
    close_parser.add_argument("--out", required=True)

    reconcile_parser = subparsers.add_parser(
        "reconcile", help="reconcile a closed window against a bank statement"
    )
    reconcile_parser.add_argument("--state", required=True)
    reconcile_parser.add_argument("--window", required=True)
    reconcile_parser.add_argument("--statement", required=True)
    reconcile_parser.add_argument("--fees", required=True)
    reconcile_parser.add_argument("--out", required=True)

    seal_parser = subparsers.add_parser(
        "seal", help="seal a fully reconciled window as immutable"
    )
    seal_parser.add_argument("--state", required=True)
    seal_parser.add_argument("--window", required=True)
    seal_parser.add_argument("--fees", required=True)

    verify_parser = subparsers.add_parser(
        "verify", help="replay the stored state and verify previously written outputs"
    )
    verify_parser.add_argument("--state", required=True)
    verify_parser.add_argument("--window", required=True)
    verify_parser.add_argument("--fees", required=True)
    verify_parser.add_argument("--out", required=True)

    recover_parser = subparsers.add_parser(
        "recover", help="clear interrupted-close/dispatch markers and stale temporary files"
    )
    recover_parser.add_argument("--state", required=True)

    dispatch_parser = subparsers.add_parser(
        "dispatch", help="write a sealed window's settlement instruction to the gateway outbox"
    )
    dispatch_parser.add_argument("--state", required=True)
    dispatch_parser.add_argument("--window", required=True)
    dispatch_parser.add_argument("--fees", required=True)
    dispatch_parser.add_argument("--spool", required=True)

    gateway_verify_parser = subparsers.add_parser(
        "gateway-verify", help="verify the sealed window against the gateway ledger and ack"
    )
    gateway_verify_parser.add_argument("--state", required=True)
    gateway_verify_parser.add_argument("--window", required=True)
    gateway_verify_parser.add_argument("--fees", required=True)
    gateway_verify_parser.add_argument("--spool", required=True)
    gateway_verify_parser.add_argument("--gateway-db", required=True)

    migrate_parser = subparsers.add_parser(
        "migrate", help="migrate a v2.0.0 clearing-state-v1 state into the current schema"
    )
    migrate_parser.add_argument("--legacy-state", required=True)
    migrate_parser.add_argument("--state", required=True)
    migrate_parser.add_argument(
        "--incremental",
        action="store_true",
        help="merge additional old-pipeline windows into a live migrated state",
    )

    mojaloop_parser = subparsers.add_parser(
        "mojaloop-check",
        help="replay the Mojaloop window-balance guard and participant-completeness check",
    )
    mojaloop_parser.add_argument("--state", required=True)
    mojaloop_parser.add_argument("--window", required=True)
    mojaloop_parser.add_argument("--fees", required=True)
    mojaloop_parser.add_argument("--snapshot", required=True)
    mojaloop_parser.add_argument("--out", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "ingest":
            result = ingest(
                state_dir=args.state,
                window=args.window,
                transfers_path=args.transfers,
                positions_path=args.positions,
                fees_path=args.fees,
            )
        elif args.command == "close":
            result = close(
                state_dir=args.state,
                window=args.window,
                fees_path=args.fees,
                out_dir=args.out,
            )
        elif args.command == "reconcile":
            result = reconcile(
                state_dir=args.state,
                window=args.window,
                statement_path=args.statement,
                fees_path=args.fees,
                out_dir=args.out,
            )
        elif args.command == "seal":
            result = seal(
                state_dir=args.state,
                window=args.window,
                fees_path=args.fees,
            )
        elif args.command == "verify":
            result = verify(
                state_dir=args.state,
                window=args.window,
                fees_path=args.fees,
                out_dir=args.out,
            )
        elif args.command == "dispatch":
            result = dispatch(
                state_dir=args.state,
                window=args.window,
                fees_path=args.fees,
                spool=args.spool,
            )
        elif args.command == "gateway-verify":
            result = gateway_verify(
                state_dir=args.state,
                window=args.window,
                fees_path=args.fees,
                spool=args.spool,
                gateway_db=args.gateway_db,
            )
        elif args.command == "migrate":
            result = migrate(
                legacy_state_path=args.legacy_state,
                state_dir=args.state,
                incremental=args.incremental,
            )
        elif args.command == "mojaloop-check":
            result = mojaloop_check(
                state_dir=args.state,
                window=args.window,
                fees_path=args.fees,
                snapshot_path=args.snapshot,
                out_dir=args.out,
            )
        else:
            result = recover(state_dir=args.state)
    except ClearingError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.exit_code
    summary = {
        "command": args.command,
        "window": result.get("window"),
        "run_id": result.get("run_id"),
        "noop": result.get("noop", False),
        "cleared_pending": result.get("cleared_pending"),
        "batch_id": result.get("batch_id"),
        "migrated_windows": result.get("migrated_windows"),
        "added_windows": result.get("added_windows"),
        "matched": result.get("matched"),
        "total_guard": result.get("total_guard"),
        "participant_complete": result.get("participant_complete"),
        "snapshot_sha256": result.get("snapshot_sha256"),
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0
