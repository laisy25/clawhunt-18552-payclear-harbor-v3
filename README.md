# Payment-clearing window refactor

A Harbor v1.4 task package (v4.0.0) for refactoring a payment-clearing window
prototype into an incremental, exact-money settlement pipeline with bank
reconciliation through tieout, real execution of the pinned Mojaloop
central-settlement facade/regression, migration and incremental cut-over of that
real old-pipeline baseline, legacy-state migration, a separate downstream
settlement gateway, sealing, auditable replay and crash recovery.

## Package layout

```text
task.toml                 Harbor task definition
instruction.md            solver-facing contract
environment/              Dockerfile, vendored Node, wheelhouse and the starting `/app`
  app/                    tieout v0.1.0, clearing starter, Mojaloop tool/source and legacy data
  node/                   pinned Node 20 Linux runtime tarball
  wheelhouse/             pinned cp312 wheels for offline install
solution/                 reference `clearing` package and solve.sh
tests/                    hidden verifier tests and an immutable tieout copy
docs/                     verification, sources, mutation and provenance records
```

## Run the task

The task needs Harbor 0.31.0 or newer and a working Docker daemon. The reference
solution can be run with:

```bash
harbor run -p . -a oracle
```

The no-op baseline is:

```bash
harbor run -p . -a nop
```

Both trials use the task's shared verifier. The environment image is built from
`python:3.12-slim-bookworm` pinned by its SHA-256 digest and installs only wheels
from `environment/wheelhouse`; the container has no network. The verifier checks
that `/sys/class/net` contains only `lo` before running the tests.

The solver-facing smoke tests can be run inside the image with:

```bash
docker build --network=none -t payclear-harbor-env:local environment
docker run --rm --network=none payclear-harbor-env:local \
  bash -lc 'cd /app && python -m pytest -q tests'
```

If the host Harbor has no cached base image, preload the image pinned in
`environment/Dockerfile` first. `docs/SOURCES.md` records the digest and the source
of every wheel.

## What the solver has to do

The solver refactors `src/clearing` while preserving the real tieout v0.1.0
package and its 144 tests. The contract in `instruction.md` covers:

- inclusive UTC cut-offs and a versioned fee schedule;
- exact integer minor units and half-even fee rounding;
- natural-key idempotency, batch conflicts and closed-window rejection;
- revision selection, corrections and cancellation deltas across windows;
- pre-aggregation completeness checks and zero-sum net positions;
- stale-revision and orphan-position breaks;
- atomic state/output handling and deterministic core outputs;
- ISO 20022 bank reconciliation through tieout, with pending/extra/ambiguous
  movements blocking seal;
- window sealing, byte-level audit replay and deterministic close/dispatch
  failpoints (`CLEARING_FAILPOINT`) with idempotent `recover`;
- migration from the real v2.0.0 `clearing-state-v1` state to the v3 schema;
- a separate downstream `settlement_gateway` process with its own SQLite ledger,
  file spool, acknowledgement protocol and crash failpoints, plus idempotent
  `dispatch` and ledger/ack integrity checks in `gateway-verify`;
- the real `mojaloop/central-settlement` facade and unbalanced-window test at fixed
  commit `60ecdc261223cbb38d9c2e41dae9cd78488c7acf` (Apache-2.0), executed under
  vendored Node 20 with controlled database/support adapters; the upstream
  regression (85 assertions), ordinary/FX baseline, balance-guard rollback and
  candidate migration are part of grading, and a separate Python `mojaloop-check`
  compatibility guard remains;
- migration and `--incremental` cut-over replay of the synthetic old-pipeline
  baseline into a live clearing state, including conflict rejection, crash
  recovery, preservation of new-system windows and audit.

## Verification

The final verification results are recorded in `docs/VERIFICATION.md`. The hidden
verifier is `tests/test_hidden.py` (65 clearing, reconciliation, real-Mojaloop
baseline/cut-over, migration, gateway, sealing, replay and recovery checks) plus
an immutable copy of tieout's original 144 tests. The environment's 149 visible
tests (144 tieout + 5 clearing/gateway/Mojaloop smoke tests) are only smoke tests
and are not the grading suite. Node 20 is vendored in the image to run the actual
unmodified Mojaloop facade and upstream regression; the tool and adapters are
byte-checked by the verifier.

## Provenance and license

- Base: tieout v0.1.0, commit `d0d9d9b2d3eeea2469f3db427fb41b38ea6a4067`,
  Apache-2.0, <https://github.com/Vinay-K-Rajith/tieout>.
- Real industrial source: Mojaloop central-settlement v17.5.0, commit
  `60ecdc261223cbb38d9c2e41dae9cd78488c7acf`, Apache-2.0. Actual unmodified
  `facade.js`, `facade.test.js`, `LICENSE.md` and `package.json` are included under
  `environment/app/vendor/mojaloop/central-settlement/` (with a verifier-side
  copy); the Python `mojaloop-check` replays the observable guard and upstream
  regression case. See `THIRD_PARTY_NOTICES.md` and `docs/SOURCES.md`.
- New task text, synthetic fixtures, tests, the Python Mojaloop compatibility
  guard, the Node 20 offline execution harness/adapters, the incremental
  migration/cut-over behavior and reference code: original to this order and
  licensed under Apache-2.0. The actual Mojaloop facade/test, Node runtime and
  tape/tapes/sinon packages are third-party under their own licenses; see
  `THIRD_PARTY_NOTICES.md`.
- The task was produced by an AI engineering agent (DeepSeek Harness). It is not a
  real client production project and does not claim a human senior-engineer
  signature. The source path is public-project reproduction, not customer-data
  desensitization.
- There is no real production data, personally identifying information or valid
  credential in the package. `docs/SOURCES.md` and `THIRD_PARTY_NOTICES.md` give
  the license and checksum inventory.
