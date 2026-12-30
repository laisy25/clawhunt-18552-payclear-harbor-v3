"""Legacy command-line entry point for the clearing prototype."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from .pipeline import close, dispatch, gateway_verify, ingest, migrate, mojaloop_check, reconcile, recover, seal, verify


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clearing",
        description="Payment-clearing, reconciliation and audit prototype.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest")
    ingest_parser.add_argument("--state", required=True)
    ingest_parser.add_argument("--window", required=True)
    ingest_parser.add_argument("--transfers", required=True)
    ingest_parser.add_argument("--positions", required=True)
    ingest_parser.add_argument("--fees", required=True)

    close_parser = subparsers.add_parser("close")
    close_parser.add_argument("--state", required=True)
    close_parser.add_argument("--window", required=True)
    close_parser.add_argument("--fees", required=True)
    close_parser.add_argument("--out", required=True)

    reconcile_parser = subparsers.add_parser("reconcile")
    reconcile_parser.add_argument("--state", required=True)
    reconcile_parser.add_argument("--window", required=True)
    reconcile_parser.add_argument("--statement", required=True)
    reconcile_parser.add_argument("--fees", required=True)
    reconcile_parser.add_argument("--out", required=True)

    seal_parser = subparsers.add_parser("seal")
    seal_parser.add_argument("--state", required=True)
    seal_parser.add_argument("--window", required=True)
    seal_parser.add_argument("--fees", required=True)

    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--state", required=True)
    verify_parser.add_argument("--window", required=True)
    verify_parser.add_argument("--fees", required=True)
    verify_parser.add_argument("--out", required=True)

    recover_parser = subparsers.add_parser("recover")
    recover_parser.add_argument("--state", required=True)

    dispatch_parser = subparsers.add_parser("dispatch")
    dispatch_parser.add_argument("--state", required=True)
    dispatch_parser.add_argument("--window", required=True)
    dispatch_parser.add_argument("--fees", required=True)
    dispatch_parser.add_argument("--spool", required=True)

    gateway_verify_parser = subparsers.add_parser("gateway-verify")
    gateway_verify_parser.add_argument("--state", required=True)
    gateway_verify_parser.add_argument("--window", required=True)
    gateway_verify_parser.add_argument("--fees", required=True)
    gateway_verify_parser.add_argument("--spool", required=True)
    gateway_verify_parser.add_argument("--gateway-db", required=True)

    migrate_parser = subparsers.add_parser("migrate")
    migrate_parser.add_argument("--legacy-state", required=True)
    migrate_parser.add_argument("--state", required=True)
    migrate_parser.add_argument("--incremental", action="store_true")

    mojaloop_parser = subparsers.add_parser("mojaloop-check")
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
    except Exception as exc:  # pragma: no cover - the prototype is intentionally rough
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0
