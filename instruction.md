# Payment-clearing window pipeline refactor

You are working in `/app` on a small payment-clearing data pipeline. The repository
already contains the real **tieout** v0.1.0 reconciliation engine (144 tests) and a
prototype `clearing` package. The prototype handles one happy-path window and is not
safe for a real clearing cut-off: it overwrites revisions, ignores the cut-off,
uses floating-point fees, does not account for orphan rows, and is not atomic.

Your job is to refactor the `clearing` package into an incremental, idempotent,
auditable settlement-window pipeline that also reconciles settled windows against
a bank statement, seals audited windows, verifies a replay, recovers from a
mid-close crash, migrates the v2.0.0 production state, migrates and incrementally
cuts over the real Mojaloop old-pipeline baseline, and hands sealed windows to a
provided downstream settlement gateway, while preserving all of tieout's
behaviour. Do not change tieout, the provided gateway, the vendored Mojaloop
snapshot or the Mojaloop baseline harness. The network is unavailable.

`src` is on `PYTHONPATH`, so the package is importable without installing it.
Run from `/app`:

```bash
python -m clearing --help
pytest -q tests
```

The existing tests are only smoke tests; the grader runs additional checks against
the contract below. `python -m clearing` is the public interface.

## Commands

```bash
python -m clearing ingest \
  --state STATE_DIR \
  --window YYYY-MM-DD \
  --transfers transfers.csv \
  --positions positions.csv \
  --fees fees.yaml

python -m clearing close \
  --state STATE_DIR \
  --window YYYY-MM-DD \
  --fees fees.yaml \
  --out OUT_DIR

python -m clearing reconcile \
  --state STATE_DIR \
  --window YYYY-MM-DD \
  --statement bank.xml \
  --fees fees.yaml \
  --out OUT_DIR

python -m clearing seal \
  --state STATE_DIR \
  --window YYYY-MM-DD \
  --fees fees.yaml

python -m clearing verify \
  --state STATE_DIR \
  --window YYYY-MM-DD \
  --fees fees.yaml \
  --out OUT_DIR

python -m clearing recover \
  --state STATE_DIR

python -m clearing migrate \
  --legacy-state LEGACY_STATE.json \
  --state STATE_DIR

python -m clearing migrate \
  --legacy-state LATER_LEGACY_STATE.json \
  --state STATE_DIR \
  --incremental

python -m clearing dispatch \
  --state STATE_DIR \
  --window YYYY-MM-DD \
  --fees fees.yaml \
  --spool SPOOL_DIR

python -m clearing gateway-verify \
  --state STATE_DIR \
  --window YYYY-MM-DD \
  --fees fees.yaml \
  --spool SPOOL_DIR \
  --gateway-db GATEWAY.db

python -m clearing mojaloop-check \
  --state STATE_DIR \
  --window YYYY-MM-DD \
  --fees fees.yaml \
  --snapshot SNAPSHOT.json \
  --out OUT_DIR
```

`ingest` validates and stages a batch. `close` validates the whole window, computes
fee-adjusted net positions, writes the deterministic core outputs, and only then
marks the window closed. `reconcile` matches the settled net positions against an
ISO 20022 bank statement, `seal` marks a fully matched window immutable, `verify`
replays the stored settlement and checks the previously written outputs, `recover`
clears durable markers left by an interrupted close/dispatch/migration, `migrate`
upgrades a v2.0.0 state, `mojaloop-check` replays the real upstream Mojaloop
window-balance guard and participant-completeness check, and `dispatch`/
`gateway-verify` integrate the sealed window with the provided downstream
settlement gateway. `STATE_DIR` is an implementation detail; callers treat it as
opaque. The requested `--out` directory receives exactly the files described
below.

Exit code `0` means success. Invalid data or a bad fee schedule exits non-zero with
a message on stderr. An illegal state transition (for example, a new file for a
closed window, or `reconcile` on a sealed window) or a conflict exits non-zero. Use
stable, non-zero codes; the grader checks success/failure, state/output atomicity,
and the reported content.

## Window lifecycle

A window moves through these states:

```text
open (staged) ──close──> closed (settled) ──reconcile(matched)──> sealed
                                                               │
                                                               └─dispatch──> dispatched
                                                                               │ gateway ack
                                                                               └─gateway-verify──> gateway-attested
```

- `ingest` only accepts an open window. An exact replay of already recorded files is
  still a no-op.
- `close` requires an open window (or is an idempotent replay of an already closed
  window) and produces the clearing outputs. A closed window is immutable except
  for the reconciliation metadata and the seal flag.
- `reconcile` requires a closed window, not a sealed one. It may be run again with a
  corrected statement while the window is still unsealed; the new result replaces
  the old reconciliation.
- `seal` requires a closed window with a matched reconciliation whose ledger run id
  matches the settled run id. A sealed window rejects new reconciliation attempts.
- A correction for a sealed (or merely closed) window is submitted under the next
  open window, exactly like any other cross-window correction.
- `verify` may run on any closed window. It never changes state.
- `mojaloop-check` requires a sealed window and records whether the upstream
  Mojaloop window-content guard and participant completeness match the sealed
  positions. A recorded unmatched check blocks `dispatch`.
- `dispatch` requires a sealed window with no unmatched upstream check. It writes
  the sealed settlement batch to the gateway outbox; it does not mark the window
  applied.
- `gateway-verify` requires a sealed, dispatched window and a gateway
  acknowledgement/ledger; it never changes state.
- `recover` may run at any time and never closes a window by itself.

Invalid transitions must fail closed and leave state unchanged.

## Real Mojaloop window-content check

`/app/vendor/mojaloop/central-settlement/` contains the unmodified Apache-2.0
`mojaloop/central-settlement` files at fixed commit
`60ecdc261223cbb38d9c2e41dae9cd78488c7acf`:

- `src/models/settlementWindow/facade.js`: the actual settlement-window facade.
  Its close path sums the window's `participantPositionChange` amounts and rejects
  before aggregation when `ledgerTotal.balanced == null` or is non-zero;
- `test/unit/models/settlementWindow/facade.test.js`: the actual unbalanced and
  balanced close regression cases;
- `LICENSE.md`, `package.json` and `PROVENANCE.md`.

The full JavaScript facade normally needs a MySQL/Knex service and Mojaloop
runtime packages. This image includes Node 20 and a controlled offline adapter so
the **actual unmodified `facade.js` and `facade.test.js` execute** under Node; no
MySQL service is present and no network is used. The adapters supply the database,
logger, settlement-model lookup and Mojaloop support values; the upstream code and
regression are real. See the "Real old-pipeline execution" section below. The
separate Python `mojaloop-check` remains a compatibility guard; do not treat its
Python replay as execution of the upstream JavaScript.

`mojaloop-check` accepts a JSON snapshot:

```json
{
  "protocol": "mojaloop-window-content-v1",
  "window": "2026-06-01",
  "upstream": {
    "project": "mojaloop/central-settlement",
    "version": "17.5.0",
    "commit": "60ecdc261223cbb38d9c2e41dae9cd78488c7acf",
    "source_file": "src/models/settlementWindow/facade.js",
    "source_lines": "301-309",
    "test_file": "test/unit/models/settlementWindow/facade.test.js",
    "test_line": 821,
    "mock_balanced": 1
  },
  "aggregation_returned_no_row": false,
  "positions": [
    {"currency": "USD", "participant": "PAYER-A", "net_minor": -10000},
    {"currency": "USD", "participant": "PAYEE-B", "net_minor": 10000}
  ]
}
```

The command must:

1. require a sealed window and the same fee digest as ingest;
2. validate the snapshot's protocol, window and pinned upstream project/commit;
3. compute the sealed window's non-zero net positions;
4. apply the upstream guard: `aggregation_returned_no_row` is a failure, and every
   currency must total exactly zero; reject an unbalanced case before treating it
   as complete;
5. compare the snapshot's non-zero positions with the sealed non-zero positions
   **as a set**; any missing or extra participant makes `participant_complete`
   false, even when the overall total is still zero;
6. write `OUT/upstream_check.json` and record the check in state, with `matched`
   true only when both the total guard passes and the participant set is complete;
7. block `dispatch` while the recorded check is unmatched. Re-running the check
   with a corrected synthetic snapshot may replace it.

`OUT/upstream_check.json` must be a JSON object with at least these fields:

- `matched` (boolean) and `participant_complete` (boolean);
- `total_guard`, one of `pass`, `fail` or `no_row`. Use `pass` only when the
  aggregate was returned and every currency total is exactly zero; use `fail` for
  a nonzero total or a general aggregate failure, and optionally `no_row` for the
  specific `aggregation_returned_no_row` case.

`matched` is true only when `total_guard` is `pass` and `participant_complete` is
true. The command exits `0` when it successfully validates the snapshot and writes
this report, **even when `matched` is false**. A malformed snapshot, wrong
protocol/window/upstream commit, unreadable input, illegal state, or a missing
sealed window exits non-zero. The `CLEARING_FAILPOINT` boundaries above still exit
`77`. Additional diagnostic fields such as `upstream`, `missing` or `extra` are
optional and not required by the contract.

The paired-missing case is the reason for the set check: removing two participants
whose amounts are exact opposites leaves a zero total, so the upstream total-only
guard alone would not prove that the window content is complete. This extension is
ours; the upstream files do not contain that extra check. A balanced snapshot
passes; the upstream unbalanced (`balanced: 1`) and null (`balanced: null`) cases
fail. The hidden suite uses the fixed upstream cases and the paired-missing and
extra-participant cases.

The vendored Mojaloop files are immutable. The verifier runs an immutable copy and
compares `/app/vendor/mojaloop/central-settlement` to it. Do not modify the
snapshot; all task data are synthetic.

## Real old-pipeline execution and migration baseline

`/app/tools/mojaloop-baseline/` is the offline execution boundary for the pinned
Mojaloop code. The image has Node 20. The tool loads the **unmodified**
`vendor/mojaloop/central-settlement/src/models/settlementWindow/facade.js` and
`test/unit/models/settlementWindow/facade.test.js`; the dependencies are
controlled adapters, not a MySQL service:

- `src/lib/db` -> in-memory Knex adapter (records the SQL and supplies the
  window/aggregate rows);
- `src/shared/logger`, `src/models/settlement/settlementModel`,
  `@mojaloop/central-services-error-handling`,
  `@mojaloop/central-services-shared` and `@mojaloop/ml-number` -> controlled
  adapters in `stubs/` and `adapter_modules/`;
- `tapes`, `tape` and `sinon` are the real test-runner packages in
  `node_modules/`.

Run the actual upstream regression:

```bash
cd /app
node tools/mojaloop-baseline/run.js --selftest
```

It must run all 85 upstream assertions and pass. The real facade/regression files
are not modified; the tool and its adapters are byte-checked by the verifier.

Build a synthetic old-pipeline migration baseline:

```bash
node tools/mojaloop-baseline/run.js \
  --fixture legacy/mojaloop-baseline.json \
  --template legacy/v2-state.json \
  --out OUT/legacy.json \
  --trace OUT/trace.json
```

`legacy/mojaloop-baseline.json` contains anonymous synthetic ordinary USD and FX
JPY windows. Each window's synthetic `legacy` projection becomes a window in the
output `clearing-state-v1` state. The tool executes the real `close()` for each
window with a controlled Knex adapter; the actual upstream code runs the
`transferFulfilment` + `fxTransferFulfilment` SQL branch, builds `tmp_swc_agg`,
applies the `MLNumber` balance guard, writes the grouped window content and runs
inside the real transaction callback. `--trace` records the SQL, the content-row
inserts, the balance values and any transaction rollback. `--strict` exits
non-zero for an unbalanced window and does not add it to the baseline. This is
real upstream JavaScript execution, but the database is an adapter and no MySQL
service is present; the limits are disclosed in the trace and docs.

The baseline is a **synthetic** projection, not customer production data. The
real upstream code is executed, but no real Mojaloop production rows, accounts or
participants are present. The task's `migrate` (and `--incremental`) consumes the
resulting v2.0.0 state. Use `legacy/fees.yaml` for the synthetic window fees; the
baseline's `settled` field is the v2.0.0 per-transfer mapping.

The hidden suite runs the actual upstream regression, the ordinary/FX baseline,
the balance-guard rollback, migration, incremental cut-over replay, conflict
rejection, failpoint recovery and a live new-system window preserved across an
incremental old-pipeline merge.

## Legacy v2.0.0 state migration

`/app/legacy/v2-state.json` is a real state file reproduced by the v2.0.0 release.
Its schema is `clearing-state-v1`; the v3 schema is `clearing-state-v2`. The
migration command must:

- accept `--legacy-state FILE --state STATE_DIR`;
- validate that the source is a `clearing-state-v1` state;
- preserve every window and its `files`, `transfers`, `positions`, `closed`,
  `run_id`, `settled`, `sealed` and `reconciliation` values;
- add the v3 `dispatch`/`pending_dispatch` defaults and the v3 schema marker;
- be idempotent for the same source (`noop` on a repeated migration);
- refuse to overwrite an existing unrelated state or a state migrated from a
  different source unless `--incremental` is explicitly requested;
- leave the target absent or complete atomically; a source/target error must not
  partially rewrite it.

With `--incremental` on a state already migrated from a `clearing-state-v1` source,
`migrate` is the live cut-over replay path:

- merge additional old-pipeline windows. A window already present must match the
  legacy window's `closed`, `fee_account`, `fees_digest`, `files`, `transfers`,
  `positions`, `run_id` and `settled` values; a mismatch is a conflict and must
  fail closed without rewriting;
- add genuinely new legacy windows, while preserving unrelated live windows and
  live seal/reconciliation/dispatch/progress fields already recorded by the new
  system;
- be idempotent for the same snapshot and for an already-merged snapshot;
- honour `CLEARING_FAILPOINT=migrate_after_state` and `recover`;
- write an incremental audit entry and report added windows.

The old-pipeline baseline produced by the real Mojaloop harness below is one such
`clearing-state-v1` source. Its `settled` field is the v2.0.0 per-transfer mapping
(not a boolean), and its windows are closed with the real pipeline's positions.

A migrated closed window must still support `close` replay, `verify`, and (after
the normal seal workflow) `dispatch`. A migrated open window must support new
ingests and closes. The migration is a real upgrade path, not a relabeling:
do not simply copy the v1 JSON file as the v3 state.

## Downstream settlement gateway

`/app/src/settlement_gateway` is a provided, **immutable** downstream system. It
has its own SQLite ledger and file spool. Read
`/app/docs/design/GATEWAY.md` for the protocol, hashes, acknowledgement shape and
failpoints. Do not modify the gateway source; the verifier runs an immutable copy
and checks that the delivered gateway package is unchanged.

After a window is sealed, `dispatch` must:

- derive one deterministic batch from the sealed non-zero net positions;
- write the instruction atomically to `SPOOL/outbox/<batch_id>.json`;
- record a durable pending dispatch marker before the write and a durable committed
  dispatch marker after it;
- be idempotent: a second dispatch must not create a second batch;
- not claim the batch is applied just because the outbox file exists.

The batch must use protocol `settlement-gateway-v1`, sorted `postings` by
`(currency, participant)`, sorted/unique zero `currency_totals`, and the
`payload_sha256` defined in the gateway document. The gateway is a separate
process; the operator runs it against the spool and its own database.

`gateway-verify` must read the acknowledgement and the gateway's read-only
`export` view and verify all of the following:

- the sealed run's dispatch marker, batch id and payload hash match;
- the batch appears exactly once in the gateway ledger and is `APPLIED`;
- the batch window, run id, postings and currency totals equal the sealed run;
- an acknowledgement exists with `APPLIED` or `DUPLICATE` and the same batch id,
  payload hash and first-application time;
- the exported account balances equal the aggregate of all exported applied
  batches (so a tampered ledger row or a missing/extra batch is detected).

A missing acknowledgement, a conflict/rejected batch, tampered account balances or
a changed acknowledgement must make `gateway-verify` fail. The gateway must not be
edited to make the check pass.

## Input formats

CSV files are UTF-8 (a BOM is allowed), comma-separated, with exactly these
columns. Blank lines are ignored. A missing, extra, duplicated or unknown column is
an error.

`transfers.csv`:

```text
window,transfer_id,revision,currency,gross,payer,payee,occurred_at
```

`positions.csv`:

```text
window,transfer_id,revision,currency,role,participant,amount
```

`window` must equal the `--window` argument. `transfer_id` and `participant` are
non-empty strings. `revision` is a positive integer. `role` is exactly `PAYER` or
`PAYEE`. `currency` is an ISO 4217 currency with a minor unit (USD has two decimal
places; JPY has zero). Amounts are decimal strings parsed exactly into integer minor
units; do not use binary floating point. `PAYER` amounts are non-positive and `PAYEE`
amounts are non-negative. For a selected transfer, the payer position must equal
`-gross` and the payee position must equal `+gross`, with the same currency and the
matching participant.

`occurred_at` is an ISO-8601 timestamp with a timezone. It is normalised to UTC. A
window `YYYY-MM-DD` has a cut-off at `HH:MM:SS` UTC from the fee schedule. A record
is accepted when `occurred_at <= cut-off` (inclusive) and rejected otherwise.

The input is a sequence of batches, not a single file. The same transfer revision
may appear more than once with identical content; that is a harmless duplicate. Two
rows with the same natural key but different content are a conflict.

* Transfer natural key: `(transfer_id, revision)`.
* Position natural key: `(transfer_id, revision, role)`.
* Replaying the exact same transfers file and positions file for a window is a
  no-op. Natural-key duplicates are ignored even when they arrive in a new file.

## Fee schedule

`fees.yaml` is a mapping with exactly these keys:

```yaml
version: 1
cutoff_utc: "17:00:00"
fee_account: "CLEARING_FEES"
currencies:
  USD:
    rate_bps: 250
    fixed_minor: 30
    min_minor: 0
    max_minor: 5000
  JPY:
    rate_bps: 100
    fixed_minor: 0
    min_minor: 0
    max_minor: null
```

All four keys of each currency rule are required. `rate_bps`, `fixed_minor` and
`min_minor` are non-negative integers. `max_minor` is a non-negative integer or
`null`; when present it must be at least `min_minor`. Unknown keys, an unsupported
version, an unknown currency, or a malformed cut-off is an error. `cutoff_utc` is a
time of day without a timezone. `fee_account` is a participant name.

For a non-zero gross amount:

```text
fee = fixed_minor + round_half_even(gross_minor * rate_bps / 10000)
fee = clamp(fee, min_minor, max_minor)  # max_minor null means no upper clamp
```

Rounding is **half-even** (banker's rounding) on the variable component, using exact
integer arithmetic. A gross of `1.00` USD at 250 bps with a 30-minor-unit fixed fee
therefore has a fee of 32, not 33. A zero-gross transfer has a fee of 0 and no fixed
fee. The fee is charged to the payee: the full postings for a transfer are payer
`-gross`, payee `+gross - fee`, and the fee account `+fee`.

The fee schedule is versioned. Each window records the digest of the schedule used
at ingest. `ingest` must reject a transfer whose currency has no fee rule; do not
defer this check to close. `close` must be called with a schedule whose canonical
fee data has the same digest; changing a rate, cut-off, minimum, maximum or account
after ingest is an error. Within one state, `fee_account` must remain the same
across all windows. Rates and cut-offs may differ between windows.

## Bank reconciliation

`reconcile` compares a closed window's settled net positions with an ISO 20022
bank statement. It must use tieout's reconciliation engine (`reconcile`) and the
installed camt connector, not a private shortcut matcher.

The expected side is generated from the window's non-zero
`(currency, participant)` net positions. For each expected movement:

- the reference is `SETTLE-<window>-<participant>`;
- the amount is the signed net position (a credit is positive, a debit is
  negative);
- the value date is the window date;
- the entry id is stable and unique within the window.

The bank side is a camt.053 or camt.054 file. Its entry description
(`AddtlNtryInf`, or remittance text) must contain the expected reference. The
default tieout matching policy is:

- kind `one_to_one`;
- amount exact, same sign;
- value date: right minus left is 0 to 2 days;
- reference: expected reference is contained in the bank description (whole-token
  matching as implemented by tieout; use a sensible minimum length);
- `BOOK` entries are eligible; pending (`PDNG`) or other filtered entries are
  reported, never silently accepted.

Banks may provide value dates one or two days after the clearing window. A bank
entry outside that date range, a missing entry, an extra entry, a wrong amount, a
duplicate/ambiguous candidate, or a pending entry must produce a break (or an
excluded record) and make `matched` false. Do not silently drop any bank row.

The command writes `OUT/reconciliation.json` atomically and records the
reconciliation metadata in state. It is idempotent: the same statement and fee
schedule produce the same bytes and run id. A malformed or unsafe XML statement,
a missing/unreadable file, or a tieout connector/spec error fails non-zero with no
state change and no reconciliation output.

`reconciliation.json` shape:

```json
{
  "window": "2026-04-01",
  "run_id": "tieout content-addressed run id",
  "spec_digest": "tieout spec digest",
  "statement_sha256": "sha256:...",
  "expected_sha256": "sha256:...",
  "ledger_run_id": "the closed window's clearing run id",
  "matched": true,
  "expected_records": 3,
  "matches": [
    {
      "id": "tieout match id",
      "rule_id": "settlement-to-bank",
      "left_ids": ["expected:..."],
      "right_ids": ["bank:..."],
      "currency": "USD",
      "difference": 0,
      "explanation": ["..."]
    }
  ],
  "breaks": [
    {
      "record_id": "bank:...",
      "reason": "unmatched",
      "detail": "no rule found a counterpart",
      "rule_id": null,
      "candidate_ids": []
    }
  ],
  "excluded": {
    "bank": [{"location": "entry 4", "reason": "status PDNG"}]
  }
}
```

`matched` is true only when there are no breaks, no excluded rows, and every
expected movement was matched. `matches` and `breaks` must be sorted
deterministically. Their record ids and break reasons are tieout's; the hidden
checks include an ambiguous duplicate and a pending entry, so an independent
matcher that does not mirror tieout's semantics will fail.

A reconciliation record stored in state must retain at least its `run_id`,
`matched`, `spec_digest`, `statement_sha256` and `ledger_run_id`. `seal` checks
that `ledger_run_id` still equals the settled window's run id.

## Revisions, corrections and windows

A transfer may have more than one revision. Revisions are identified by the integer
`revision`, not by file order. For a window `W`, consider all revisions whose
`window` is less than or equal to `W`; the highest revision is the candidate. Settle
the candidate only when its `window` is `W`. A lower revision in `W` is stale and
must be reported as a break, not settled.

A correction is a higher revision submitted under a later window. If the transfer
was already settled in an earlier closed window, settle only the **delta** between
the new target and the latest settled revision. The delta for the payer, payee and
fee account is the target posting minus the previously settled posting. If this is
the transfer's first settlement, the delta is the full target posting. A revision
with gross `0.00` cancels the previous settlement by producing the exact reverse
delta; its fee is 0.

For a given `transfer_id`, `currency`, `payer` and `payee` must not change between
revisions. A change is a conflict.

A window is closed once. New files for a closed window are rejected, except that an
exact replay of files already recorded for that window is a no-op. Replay is
recognized by file kind and the SHA-256 of the exact file bytes; the file name is
provenance and does not change idempotency. Corrections and cancellations must be
submitted under the next open window. Windows must close chronologically: if an
earlier window with ingested data is still open, closing a later window is an
error; and an earlier window cannot be closed after a later window has already
closed. A window must have been ingested before it can close. Closing a window
again with the same inputs and fee schedule must be a no-op that writes the same
deterministic core outputs.

## Settlement checks and breaks

Before any aggregation, close must validate every selected transfer:

* both a `PAYER` and a `PAYEE` position exist for its revision;
* no other position roles exist for that revision;
* currency, participant and amount match the transfer;
* the transfer's currency has a fee rule.

A missing or inconsistent selected position aborts the close. The window must remain
open, no partial output may be left in `--out`, and a later corrected ingest must be
able to close it.

Rows that are not used for settlement must still be accounted for. A transfer row
that is not the selected revision is a `STALE_REVISION` break. A position row that
is not consumed by a selected transfer is an `ORPHAN_POSITION` break, including a
position for an unknown transfer/revision. Do not silently drop these rows.

After fee and revision adjustments, each currency's debit and credit postings must
sum to zero, and the net positions must sum to zero. An accounting imbalance is an
internal error; do not write a successful result for it.

## State, atomicity and audit replay

All state transitions must be fail-closed and atomic:

* A rejected ingest, close, reconcile, seal or verify must leave `STATE_DIR`
  unchanged.
* A rejected close must not create or modify `--out`, and must leave the window
  open.
* State writes use a temporary file and an atomic rename. Output files are written
  as a set and only after all validation and fee computation has succeeded.
* If the same files are ingested again, no duplicate records are created.
* If the same closing command is repeated, `manifest.json`, `positions.json`,
  `ledger.json` and `breaks.json` must be byte-identical. The provenance files may
  differ.
* `seal` is idempotent once sealed. `recover` is idempotent. `verify` is read-only.

### `verify` (auditable replay)

`verify --state S --window W --fees F --out OUT` must:

1. require a closed window and the same fee digest as ingest;
2. recompute the canonical clearing result from state without modifying it;
3. require `OUT/manifest.json`, `positions.json`, `ledger.json` and `breaks.json`
   to exist and to match the replay byte-for-byte;
4. if the window has a reconciliation record, require `OUT/reconciliation.json` and
   check its `run_id`, `matched` flag and `ledger_run_id`;
5. if the window is sealed, require a matched reconciliation;
6. exit non-zero on any mismatch, missing file, or inconsistent stored run id.

A tampered output file, a tampered reconciliation file, a missing reconciliation
file for a reconciled window, or a state/window inconsistency must be detected.
`verify` must not create, modify or delete any state or output file.

### Crash recovery and deterministic failpoints

`close` must leave a durable intent before it replaces the output directory and
must commit the closed window state only after the output is complete. The
following test-only environment variable must be honored exactly:

- `CLEARING_FAILPOINT=close_after_output`: exit with code `77` immediately after
  the output directory is complete, but before the window is marked closed.
- `CLEARING_FAILPOINT=close_after_state`: exit with code `77` after the window is
  marked closed, before the audit log is appended.
- `CLEARING_FAILPOINT=dispatch_after_outbox`: exit with code `77` after the
  outbox instruction is written, before the committed dispatch marker is recorded.
- `CLEARING_FAILPOINT=dispatch_after_state`: exit with code `77` after the
  committed dispatch marker is recorded, before the audit log is appended.
- `CLEARING_FAILPOINT=migrate_after_state`: exit with code `77` after the v3 state
  is written, before the migration audit entry is appended.
- `CLEARING_FAILPOINT=mojaloop_after_output`: exit with code `77` after the
  upstream-check JSON is written, before the committed check record is stored.
- `CLEARING_FAILPOINT=mojaloop_after_state`: exit with code `77` after the check
  record is stored, before the audit entry is appended.

When the variable is unset, normal operation is unchanged. A process killed at any
boundary must leave state that `recover` can clean up. `recover` must:

- clear any pending-close marker an interrupted close left behind;
- clear any pending-dispatch marker an interrupted dispatch left behind;
- remove stale temporary state/output/dispatch files it can identify from those
  markers;
- report the windows whose pending marker it cleared (`cleared_pending` in the
  JSON summary on stdout; an empty list when nothing needed clearing);
- not finalize or reopen a window by itself;
- be idempotent.

After `recover`, running `close`, `dispatch` or `migrate` again must be safe: it
either completes the interrupted operation or replays the already committed
result. The final `verify`/`gateway-verify` must pass. The grader may also send a
normal process kill rather than using the failpoint; both must be recoverable. The
provided gateway has its own failpoints in `/app/docs/design/GATEWAY.md`; they are
separate process boundaries.

## Output files

`close --out OUT` writes the six files below under `OUT`. `reconcile --out OUT`
writes `reconciliation.json` (described above) under the same directory and does
not overwrite the six clearing files.

### `manifest.json`

```json
{
  "window": "2026-02-02",
  "run_id": "a stable content hash",
  "engine_version": "1.0.0",
  "fees_digest": "sha256 of canonical fee data",
  "cutoff_utc": "17:00:00",
  "fee_account": "CLEARING_FEES",
  "prior_windows": ["2026-02-01"],
  "counts": {
    "settled_transfers": 1,
    "breaks": 0,
    "currencies": 1
  },
  "currencies": ["USD"]
}
```

`run_id` is a content hash of the deterministic settlement result (at minimum the
window, fee data, ledger, positions and breaks). It must not depend on file names,
file hashes, row order, timestamps or the order in which batches were ingested.
`prior_windows` is the sorted list of earlier windows that supplied a previously
settled revision used in this close.

### `positions.json`

```json
{
  "window": "2026-02-02",
  "positions": [
    {"currency": "USD", "participant": "PAYER-A", "net_minor": -10000},
    {"currency": "USD", "participant": "PAYEE-B", "net_minor": 9720},
    {"currency": "USD", "participant": "CLEARING_FEES", "net_minor": 280}
  ],
  "currency_totals": [
    {"currency": "USD", "net_minor": 0}
  ]
}
```

`positions` is sorted by currency then participant and omits zero balances.
`currency_totals` includes every currency settled in the window, sorted by currency.

### `ledger.json`

```json
{
  "window": "2026-02-02",
  "entries": [
    {
      "transfer_id": "T-100",
      "revision": 1,
      "prior_revision": null,
      "currency": "USD",
      "target_gross_minor": 10000,
      "target_fee_minor": 280,
      "prior_gross_minor": 0,
      "prior_fee_minor": 0,
      "postings": [
        {"role": "PAYER", "participant": "PAYER-A", "amount_minor": -10000},
        {"role": "PAYEE", "participant": "PAYEE-B", "amount_minor": 9720},
        {"role": "FEE", "participant": "CLEARING_FEES", "amount_minor": 280}
      ]
    }
  ]
}
```

`entries` is sorted by `transfer_id` then revision. `postings` is always the three
roles in the order PAYER, PAYEE, FEE and contains the delta amounts for this window.
The target and prior amounts are cumulative values and are included for audit.

### `breaks.json`

A JSON array. Each object has `record_type`, `window`, `transfer_id`, `revision`
and `reason`. Position breaks additionally have `role`, `participant`, `currency`
and `amount_minor`.

```json
[
  {
    "record_type": "transfer",
    "window": "2026-02-02",
    "transfer_id": "T-OLD",
    "revision": 1,
    "reason": "STALE_REVISION"
  },
  {
    "record_type": "position",
    "window": "2026-02-02",
    "transfer_id": "T-ORPHAN",
    "revision": 1,
    "role": "PAYER",
    "participant": "X",
    "currency": "USD",
    "amount_minor": -1000,
    "reason": "ORPHAN_POSITION"
  }
]
```

Sort breaks by record type, transfer id, revision and role.

### `sources.json`

Provenance for the files ingested into this window. It contains `window` and a
`files` array. Each item has `kind` (`transfers` or `positions`), `name`, `sha256`
and `rows`. Sort items by kind, name and hash. This file is provenance; it may
change when the same data is supplied in a different file. Do not use it to compute
`run_id`.

### `audit.json`

A small run record with `window`, `run_id`, `started_at`, and `finished_at`
(UTC timestamps), and `command` (`close`). Timestamps may differ between otherwise
identical closes. They are audit data, not part of the deterministic comparison.

## Non-negotiable constraints

* Do not modify tieout or its tests. All 144 original tieout tests must still pass.
* Do not modify `settlement_gateway` or its protocol. The verifier runs an immutable
  copy and checks the delivered gateway files. The gateway is a separate system,
  not part of `clearing`.
* Do not modify the vendored Mojaloop source or its upstream cases. The verifier
  keeps an immutable copy and compares it with the delivered snapshot.
* Use tieout's real reconciliation API/connectors for `reconcile`; do not replace
  the task with a private one-to-one matcher.
* Implement the `CLEARING_FAILPOINT` close, dispatch and migration boundaries
  exactly; they are test-only and must not change normal runs. The gateway's
  `GATEWAY_FAILPOINT` boundaries are provided and must not be altered.
* Do not use the network.
* Keep amounts as integers in minor units internally; no binary floating point for
  money or fees.
* Do not require packages that are not already installed in the image.
* `STATE_DIR` is private to your implementation; graders exercise the CLI, not an
  internal state schema. However, all state transitions must be durable and atomic.
* Do not leave the process in a partially-updated state if a command fails.
* Do not write the answers to a fixed location or depend on test file names.
* Keep the clearing output JSON shapes, the reconciliation JSON shape and the
  break/match field names stable; add no required fields beyond what is shown, and
  do not omit shown fields.

When you are done, run `pytest -q tests` and `python -m clearing --help`. The visible
tests are smoke tests; the grader checks the full contract above.
