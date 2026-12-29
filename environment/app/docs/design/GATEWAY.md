# Downstream settlement gateway

`settlement_gateway` is a small, deterministic downstream system that owns a
separate SQLite ledger and consumes settlement instructions from a file spool. It
is provided as part of the environment and is **not part of the `clearing`
package**. Do not modify it; the verifier runs an immutable copy.

## Commands

```bash
python -m settlement_gateway init --db GATEWAY.db
python -m settlement_gateway run --db GATEWAY.db --spool SPOOL --once
python -m settlement_gateway export --db GATEWAY.db
```

`run` scans `SPOOL/outbox/*.json` in filename order and writes one acknowledgement
to `SPOOL/acks/<batch_id>.json` per instruction. It moves consumed instructions to
`SPOOL/archive/`. A failure injection point in `GATEWAY_FAILPOINT` exits with
code 77 after the named durable boundary:

- `after_ledger_before_ack`: the batch and account balances are committed, but the
  acknowledgement has not been written;
- `after_ack_before_cleanup`: the acknowledgement is written, but the outbox file
  has not been moved.

The gateway is idempotent by `batch_id`: if a batch is received again with the
same payload it is acknowledged `DUPLICATE` without changing the ledger; the same
`batch_id` with a different payload is `REJECTED`.

## Instruction

A clearing implementation writes an instruction atomically to
`SPOOL/outbox/<batch_id>.json`. The protocol is `settlement-gateway-v1`:

```json
{
  "protocol": "settlement-gateway-v1",
  "batch_id": "2026-04-01-<run-id>",
  "window": "2026-04-01",
  "run_id": "<clearing run id>",
  "currency_totals": [{"currency": "USD", "net_minor": 0}],
  "postings": [
    {"currency": "USD", "participant": "CLEARING_FEES", "net_minor": 280},
    {"currency": "USD", "participant": "PAYEE-B", "net_minor": 9720},
    {"currency": "USD", "participant": "PAYER-A", "net_minor": -10000}
  ],
  "payload_sha256": "<canonical payload hash>"
}
```

`payload_sha256` is `sha256` of the canonical JSON of the six fields
`protocol, batch_id, window, run_id, currency_totals, postings` (sort keys,
compact separators, UTF-8). `currency_totals` must be sorted by currency, unique,
and exactly zero for each currency. `postings` must be sorted by
`(currency, participant)` and unique. The gateway rejects violations with a
`REJECTED` acknowledgement and does not touch its ledger.

An acknowledgement has:

```json
{
  "protocol": "settlement-gateway-v1",
  "batch_id": "...",
  "window": "...",
  "run_id": "...",
  "payload_sha256": "...",
  "status": "APPLIED",
  "applied_at": "2026-04-01T18:00:00Z",
  "reason": null
}
```

`applied_at` is the first application time, including for a later `DUPLICATE`.
`export` prints batches (with their protocol, totals and postings) and account
balances; it is the gateway's read-only view. The clearing side must not edit the
gateway database or its source.

## Required clearing integration

After a window is sealed, `dispatch` writes the settlement instruction derived
from the sealed net positions to the outbox. It must be idempotent and must
record a durable dispatch marker before/around the write. `gateway-verify` checks
that the batch is present exactly once, has the expected payload hash and
postings, has an applied acknowledgement, and that the exported account balances
are the aggregate of the exported applied batches. A missing ack, a duplicate
batch, a changed payload, a changed ledger balance or a changed ack is an error.

`CLEARING_FAILPOINT=dispatch_after_outbox` exits with code 77 after the outbox
file is written but before the clearing state records the dispatch; `recover`
must clear the dangling dispatch marker. The provided gateway's failpoints are
`GATEWAY_FAILPOINT=after_ledger_before_ack` and
`GATEWAY_FAILPOINT=after_ack_before_cleanup`.

The gateway is intentionally small and deterministic. It is still a separate
system: it has its own database, its own spool lifecycle, its own acknowledgement
file and its own crash boundaries. The clearing state must never pretend that a
batch is applied merely because a file was written to the outbox.
