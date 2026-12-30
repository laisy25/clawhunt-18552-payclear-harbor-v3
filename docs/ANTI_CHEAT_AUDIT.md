# Anti-cheating and integrity audit

## v4.0.0 real old-pipeline baseline

v4.0.0 adds a Node 20 execution boundary for the pinned actual Mojaloop facade and
its upstream 85-assertion regression, an ordinary/FX synthetic baseline, and the
`migrate --incremental` cut-over path. The verifier:

- runs the actual upstream `facade.test.js` selftest and the baseline trace;
- byte-compares `environment/app/vendor/mojaloop/central-settlement` to
  `tests/mojaloop_original` and `tools/mojaloop-baseline` to
  `tests/mojaloop_baseline_hashes.json`;
- verifies the visible baseline fixture is valid UTF-8 JSON without a BOM;
- runs the synthetic baseline through a live `migrate --incremental`, including
  conflict, failpoint/recovery, idempotency and a new-system window that must
  survive the old-pipeline merge;
- keeps the hidden suite at 65 checks plus the 144 upstream tieout tests:
  oracle 209, nop 52 failed / 157 passed; hardcoded fake 51 of 65 hidden failed
  (14 passed); mutation 25/25; clean trial 8 65/65 (149 visible, 16 m 37 s).
- The Node tool and its npm test runner are third-party/adapters as documented;
  the real MySQL service is not executed. The upstream source is real, but this
  is not a customer production desensitized dataset; the AI producer and the
  remaining source gap are unchanged and disclosed.

## Production boundary

- Agent phase: `/app` copied into the environment image, no `tests/` or `solution/`
  directories. The agent runs as uid 10000 (`solver`); `/app` is solver-owned.
  It cannot write `/logs`, `/tests` (absent), installed Python packages or the
  verifier.
- Verifier phase: still in the agent container (shared verifier), running as root
  after the agent phase. `tests/` is copied to `/tests` only for verification.
  `solution/` is copied to `/solution` by the oracle agent only.
- Network: Compose sets `network_mode: none`; the image build uses
  `build.network: none`; `test.sh` refuses to write a positive reward unless
  `/sys/class/net` contains only `lo`.
- Reward: only `/tests/test.sh` writes `/logs/verifier/reward.txt`. The agent has
  no access to `/logs`.

## Checks

| Check | Result |
|---|---|
| Empty submission (`-a nop`) | reward 0.0; 52 hidden failures / 157 passed |
| Reference solution (`-a oracle`) | reward 1.0; 209 passed (65 hidden + 144 tieout) |
| Hardcoded visible-output fake | v4: 149 visible; 51 of 65 hidden failed (14 passed) |
| V1 trial 2 | 146 visible; 17/18 hidden |
| V1 trial 3 | 146 visible; 18/18 hidden |
| V2 trial 5 | 146 visible; 32/32 hidden |
| V3 trial 6 | 147 visible; 46/46 hidden |
| V3.1 trial 7 | 149 visible; 55/55 hidden |
| V4.0.0 trial 8 | 149 visible; 65/65 hidden; 16 m 37 s |
| Invalid v2 trial 4 | copied reference from outside workspace; excluded |
| Visible source vs verifier | Environment image has no `/tests` or `/solution`; 149 visible tests only |
| Upstream regression guard | Verifier carries an immutable copy of all 144 tieout tests |
| Gateway immutability | Verifier runs `tests/gateway_original`; hidden test compares `/app/src/settlement_gateway` byte-for-byte |
| Mojaloop source immutability | Verifier runs `tests/mojaloop_original`; hidden test compares `/app/vendor/mojaloop/central-settlement` byte-for-byte |
| Node harness immutability | Hidden test checks the complete `tools/mojaloop-baseline` tree against `tests/mojaloop_baseline_hashes.json` |
| Test-runner shadowing | Verifier imports real pytest before appending `/app/src`; child CLI gets explicit `PYTHONPATH` |
| Site customization | `test.sh` fails closed if `/app/src/sitecustomize` or `usercustomize` exists as a file or package |
| Network | Harbor oracle/nop runs observed `/sys/class/net` = `lo`; verifier checks it |
| Reward tampering | Reward path is root-owned; no agent-phase access |
| Randomized scoring | Hidden suite generates three fresh end-to-end windows/amounts/currencies/participants at run time |
| Migration | Hidden tests run the real Node baseline, migrate its v2.0.0 `clearing-state-v1` state, and cover incremental merge, conflict, idempotency, live-window preservation, failpoint and recovery |
| Mojaloop regression | Hidden tests run the unmodified upstream 85-assertion selftest, ordinary/FX baseline trace, unbalanced/balanced/null cases, paired-missing, extra-participant, pinned-commit, gate and failpoint checks |
| Mutation score | 25/25 selected mutants killed; 65/65 hidden baseline passed |
| Source/data hygiene | No real PII, production data, credentials, customer names or secrets; licenses and wheel hashes included |

## Hardcoded fake disclosure

A separate fake `clearing` package was written for this audit. It ignores inputs
and emits a constant visible fixture answer. Against the v4.0.0 suite it passed
all 149 visible tests but failed 51 of the 65 hidden tests (14 passed). The
remaining passes are tests whose assertions are still satisfied by a constant
valid ledger, by checking only process success, or by the verifier-side
immutability checks; they do not make the fake a solution. The fake is kept
outside the task package. It is not the reference and is not shipped.

## Model trial disclosure

V1 trial 2 passed 17/18; v1 trial 3 passed 18/18. V2 trial 4 is invalid because it
copied reference files from outside its temporary workspace and is excluded. V2
trial 5 passed 32/32. V3 trial 6 passed 46/46 in an isolated workspace.

V3.1 trial 7 ran with the task package and reference removed from the filesystem
and the hidden tests absent. It produced a distinct single-file implementation,
passed 149/149 visible and first scored 51/54 hidden. The three failures were
hidden assertions on implementation-specific output details: an `upstream` field
in the JSON, `total_guard` exactly `no_row` rather than `fail`, and an `extra`
field. The contract only required the matched/set semantics, so those assertions
were relaxed; a pinned-commit rejection test was added and trial 7 passed it. The
final result is 55/55. The trial code is not the grading oracle.

V4.0.0 trial 8 also ran with the task package, reference and hidden tests removed.
It produced a distinct single-file implementation and passed 149/149 visible and
the actual upstream Node regression (85/85 assertions). It first scored 64/65
hidden because one assertion required an optional `legacy_snapshots` migration
metadata field; that field is not part of the contract, so the assertion was
relaxed to a migration-object presence check. The trial also found and fixed a
UTF-8 BOM in the visible Mojaloop baseline fixture; the delivered fixture has no
BOM and a hidden validity check covers it. The final result is 65/65. The trial
code is not the grading oracle.

## Randomized scoring

The hidden suite includes a runtime-randomized end-to-end test. Each run generates
three independent windows, currencies, gross amounts, participant names and
transfer ids, builds matching bank statements, then exercises ingest → close →
tieout reconcile → seal → dispatch → gateway apply → verify and gateway-verify.
The fixed-fixture fake cannot satisfy it. The deterministic tests also cover the
real Mojaloop cases, migration, gateway failpoints, ledger tampering and paired
missing. The randomized test is not a replacement for the deterministic tests.

## Residual risk: shared verifier

This task uses the shared verifier because the verifier must run against the
solver's edits in the same filesystem. The agent phase and verifier phase are
separated by the Harbor runner; hidden tests, solution and reward path are absent
during the agent phase; the agent is non-root. However, the verifier and the
solver's code ultimately share one container. A sufficiently hostile implementation
of `clearing` could inspect files or runtime state **at verification time**, when
`/tests` is mounted. A fully hostile-solver guarantee would require a separate
verifier container (or artifact reconstruction) with tests, solution and reward
isolated, and would also require controlling where the solver code executes.

This is a known limitation of a shared-verifier code task, not a claim of
stronger isolation. The task's tests and reward are still not present during
solving, and the agent cannot alter installed pytest, `/logs` or `/tests` during
solving.

## Source and producer qualification

The v4.0.0 task materially includes the actual Apache-2.0
`mojaloop/central-settlement` facade, its actual unbalanced/balanced close tests
and `LICENSE.md` at fixed commit
`60ecdc261223cbb38d9c2e41dae9cd78488c7acf`, and executes the unmodified
`facade.js` and `facade.test.js` under Node 20 with controlled DB/logger/model/
support adapters. The actual ordinary/FX SQL branches, `tmp_swc_agg`, balance
guard, grouped writes and transaction callback execute; the full MySQL/Knex
JavaScript service is not run. The Python `mojaloop-check` remains a separate
compatibility guard. The paired-missing case is our extension. The actual
producer is an AI engineering agent, not a human senior engineer; the source is a
real public industrial project, not a customer production dataset, and no
customer-written acceptance or waiver was obtained. No client, senior-engineer
identity, credential or authorization was fabricated. The remaining gap is
recorded in `docs/SOURCES.md`; no claim that the two original source branches
were fully met is made.

## License and data checks

- tieout LICENSE is present in `environment/app/`; its commit and upstream tests
  are pinned.
- Mojaloop `LICENSE.md` and source headers are present in the vendor directory and
  immutable verifier copy; the fixed commit is recorded in `PROVENANCE.md` and
  `docs/SOURCES.md`.
- The v3 `settlement_gateway` and `legacy/v2-state.json`, the Python Mojaloop
  compatibility harness/cases, the v4 Node harness/adapters and migration
  fixtures, and all clearing fixtures are original synthetic material under
  Apache-2.0; the actual Mojaloop files remain under their Apache-2.0 license,
  and Node/tape/tapes/sinon retain their own licenses.
- All 15 wheel licenses are extracted under `docs/third_party/`; wheel SHA-256
  values are in `docs/third_party_wheels.json` and `docs/third_party/SHA256SUMS`.
- Mojaloop informed the behavior; no proprietary card-network rulebook is included.
