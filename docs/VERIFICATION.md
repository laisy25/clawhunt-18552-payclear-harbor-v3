# Verification record

## v4.0.0 real old-pipeline execution and cut-over

v4.0.0 adds Node 20 execution of the unmodified Mojaloop facade/test, the real
upstream 85-assertion regression, an ordinary/FX synthetic baseline, the
`migrate --incremental` cut-over path and the corresponding 10 additional checks
(hidden suite 65; 209 total with the 144 tieout tests). The upstream facade/test,
Node tool, adapter tree and `node_modules` are byte-checked by the verifier.

| Trial | Reward | Result | Job |
|---|---:|---|---|
| oracle-v4c | 1.0 | 209 passed in 118.35 s | 17 m 23 s including a 12 m image build |
| nop-v4b | 0.0 | 52 failed / 157 passed | image cached |
| independent trial 8 | n/a | 149 visible; 65/65 hidden; 16 m 37 s; 56 responses, 105,368 input, 110,564 output | clean workspace, task/reference removed |
| mutation | n/a | 25/25 killed; baseline 65 | see docs/MUTATION_REPORT.md |

Trial 8 first scored 64/65 because the hidden test required an optional
`legacy_snapshots` migration metadata field. That field was not in the contract;
the assertion was relaxed to a migration-object presence check. The trial also
found and fixed a UTF-8 BOM in the visible baseline fixture; the delivered fixture
now has no BOM and a hidden validity check covers it. Node 20 is vendored
(25 MB tarball, extracted with Python lzma because the slim image has no xz).
The database/support packages inside the Node harness are controlled adapters;
the actual upstream facade.js, facade.test.js and their SQL/guard/transaction code
execute, while MySQL is not present. The paired-missing case remains our extension.

## Environment

- Harbor 0.31.0
- Docker 29.1.3 (ordinary-user isolated Docker)
- Python 3.12.3
- pytest 9.2.0
- Base image pinned to
  `python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2`
- Environment image builds with `docker build --network=none` from the pinned base
  and `environment/wheelhouse/`; no network install is used.
- Runtime container has no network. The verifier checks that `/sys/class/net` is
  exactly `lo`.

## v3.2.0 source/schema corrections

v3.2.0 changes only top-level source notices (`NOTICE`, `THIRD_PARTY_NOTICES.md`,
`README.md`) and the `instruction.md` definition of the `mojaloop-check` output
schema/exit semantics. It changes no solution or test code. The functional
tree and its trial 7 / mutation evidence remain the v3.1.0 tree.

The v3.2.0 archive was rechecked: oracle reward 1.0, 199 passed in 110.15 s;
nop reward 0.0, 47 failed / 152 passed in 82.31 s. The copied evidence files are
the v3.2.0 runs. The v3.1.0 figures below are retained as the functional-tree
record.

## Final v3.1.0 functional Harbor trials

Commands, run from the task directory:

```bash
harbor run -p . -a oracle
harbor run -p . -a nop
```

| Trial | Reward | Verifier result | Artifact |
|---|---:|---|---|
| oracle-v31 | 1.0 | 199 passed (55 hidden clearing/migration/gateway/Mojaloop tests + 144 original tieout tests) in 119.51 s | `docs/evidence/oracle-test-stdout.txt`, `docs/evidence/oracle-reward.txt` |
| nop-v31 | 0.0 | 47 failed, 152 passed in 100.56 s | `docs/evidence/nop-test-stdout.txt`, `docs/evidence/nop-reward.txt` |

The oracle trial took about 3 m 21 s end-to-end; the nop trial took about 2 m 45 s.
The raw Harbor job directories are kept outside the task package for author
audit. The task package does not include the raw job logs, which contain local
paths.

The v3.1.0 delta over v3.0.0 is the real Mojaloop source/replay integration and
the pending-bank break/excluded compatibility fix. Historical v3.0.0 results were
190 passed (46 hidden + 144 upstream) and 39 failed / 151 passed; v2.0.0 was 176
passed and 27 failed; v1 was 162 passed and 13 failed.

## Visible smoke tests

Inside the environment image, as the non-root `solver` user:

```text
149 passed in 9.21s
```

These are 144 upstream tieout tests plus 5 clearing/gateway/Mojaloop smoke tests.
They are not the grading suite.

## Hidden verifier integrity

The verifier is `tests/test.sh` plus `tests/run_verifier.py`. `test.sh`:

1. writes the reward under `/logs/verifier/`;
2. fails closed if the runtime network namespace is not isolated;
3. rejects a solver-supplied `sitecustomize`/`usercustomize` module or package in
   `/app/src`;
4. invokes `run_verifier.py`, which imports the real pytest **before** appending
   solver code to `sys.path`, then appends `/app/src` for the upstream tieout
   tests and sets an explicit `CLEARING_PYTHONPATH` for the solver's child CLI.

The verifier itself runs as root. The agent runs as `solver` (uid 10000), so it
cannot modify the installed pytest, `/logs` or the verifier files, which are
root-owned/absent during the agent phase. The shared-verifier lint note applies:
the verifier uses the agent container after the agent has finished. See
`docs/ANTI_CHEAT_AUDIT.md` for the threat model and residual risk.

The gateway has a verifier-side immutable copy under
`tests/gateway_original/settlement_gateway/`; the Mojaloop facade, test cases,
license and package metadata have an immutable copy under
`tests/mojaloop_original/central-settlement/`. Hidden tests run those copies and
check that `/app/src/settlement_gateway` and
`/app/vendor/mojaloop/central-settlement` are byte-identical to them.

## Empty, adversarial and randomized baselines

- `nop` (no edits) produced reward 0.0: 52 hidden checks failed while 157 tests
  passed. The empty submission is not accepted.
- Hardcoded visible-output fake: it passed all 149 visible tests but failed 51 of
  the 65 hidden tests (14 passed). It is not part of the task package.
- Hidden tests include a randomized end-to-end test. It generates three fresh
  windows, currencies, amounts, participants, transfers and bank statements at
  run time, then exercises ingest → close → tieout reconcile → seal → dispatch →
  gateway apply → verify/gateway-verify. It is not a fixed-fixture hardcoding
  target. The deterministic hidden tests also use varied scenarios.
- Independent model trials: v1 trial 3 passed 18/18 hidden; v2 trial 5 passed
  32/32; v3 trial 6 passed 46/46; v3.1 trial 7 passed 55/55; v4.0.0 trial 8
  passed 65/65. V2 trial 4 is invalid because it copied reference files from
  outside its trial workspace; it is disclosed in `docs/MODEL_TRIAL.md` and not
  counted.
- V3 trial 6 first scored 45/46 and v3.1 trial 7 first scored 51/54: the failures
  were hidden assertions on implementation-specific output details (an empty
  `excluded` object, an optional upstream-output object and `total_guard` label).
  The assertions were relaxed to the contract; trial 7 also passed the added
  pinned-commit rejection test. The reference and trials then passed the final
  suites.
- V3 trial 6 and v3.1 trial 7 were run with the task package and reference removed
  from the filesystem, an encrypted backup outside the workspace and no hidden
  tests in the workspace. See `docs/MODEL_TRIAL.md` for the exact session/token
  data.

## Mojaloop source integration (v4.0.0)

- `environment/app/vendor/mojaloop/central-settlement/` contains the actual
  Apache-2.0 `mojaloop/central-settlement` v17.5.0 files at commit
  `60ecdc261223cbb38d9c2e41dae9cd78488c7acf`: `facade.js`
  (guard at lines 301-309), `facade.test.js` (unbalanced close at line 821 and
  balanced close at line 990), `LICENSE.md`, `package.json` and `PROVENANCE.md`.
- v4.0.0 vendors Node 20.18.1 and executes the unmodified `facade.js` and
  `facade.test.js` under controlled DB/logger/model/support adapters. The
  upstream 85-assertion regression passes, and the actual ordinary+FXP `close()`
  SQL branches, `tmp_swc_agg`, balance guard, grouped writes and transaction
  callback execute. MySQL/Knex, logger, settlement model and the `@mojaloop`
  support packages are adapters, not a live Mojaloop service; that limitation is
  disclosed.
- The Python `mojaloop-check` command remains a separate compatibility guard for
  the observable total guard and regression case. It is not a substitute for the
  Node execution, and the instruction says so.
- Hidden tests run the real Node selftest and ordinary/FX baseline trace, then
  cover balanced (`balanced: 0`), unbalanced (`balanced: 1`), null/no-row,
  paired-missing, extra-participant, pinned-commit, migration/cut-over,
  incremental merge/conflict, dispatch gate, failpoint recovery and source
  immutability.
- The mapping and remaining source gap (no customer production desensitized
  dataset; AI producer; actual source is public industrial code, not a customer
  system; full MySQL/Mojaloop service not run) are in `docs/SOURCES.md`.

## Static checks

`harbor lint` reports two findings:

1. `shared-verifier` — intentional, because the verifier must execute the solver's
   edited `/app/src`, as discussed above.
2. `environment/docker-compose.yaml [invalid-task-config]` — the local Compose CLI
   rejects Harbor's lint-only `--no-env-resolution` flag. The same file passes
   `docker compose config` and is used successfully by the actual Harbor oracle
   and nop runs. No other lint finding is reported.

No `unknown-config-field`, `invalid-task-files`, `verifier-runtime-install` or
`verifier-network-download` finding is reported. The Compose file is kept because
it is what enforces `network_mode: none` for the agent and verifier phases on this
Harbor/Docker provider.

## Version identification

The final tree hash and per-file SHA-256 values are in `docs/MANIFEST.sha256`.
The final v4.0.0 mutation run is 25/25 killed (baseline 65 passed); see
`docs/MUTATION_REPORT.md` and `docs/mutation_results.json`.

If code or tests change after this record, this file and the manifest are stale
and the final Harbor trials must be repeated.
