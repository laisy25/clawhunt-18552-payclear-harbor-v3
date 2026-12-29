"""Command-line entry point for the downstream settlement gateway."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from . import __version__
from .store import GatewayError, export_db, init_db, run_once


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="settlement_gateway",
        description="Deterministic downstream settlement-gateway ledger.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="create the gateway ledger")
    init_parser.add_argument("--db", required=True)

    run_parser = subparsers.add_parser("run", help="consume outbox instructions")
    run_parser.add_argument("--db", required=True)
    run_parser.add_argument("--spool", required=True)
    run_parser.add_argument("--once", action="store_true")

    export_parser = subparsers.add_parser("export", help="print the ledger as JSON")
    export_parser.add_argument("--db", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            init_db(args.db)
            print(json.dumps({"command": "init", "db": str(args.db)}))
        elif args.command == "run":
            results = run_once(args.db, args.spool)
            print(
                json.dumps(
                    {"command": "run", "processed": len(results), "acks": results},
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        else:
            print(
                json.dumps(
                    export_db(args.db), ensure_ascii=False, sort_keys=True
                )
            )
    except GatewayError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
