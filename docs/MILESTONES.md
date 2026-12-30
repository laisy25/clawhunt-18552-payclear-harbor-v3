# Milestones, dependency graph and checkpoints

The work was executed by one AI engineering agent in a compressed delivery
window. The logical milestones and dependencies are below; their actual wall
timestamps, wait durations and token counts are in `docs/TOKEN_USAGE.md`.

## Milestone graph

```mermaid
flowchart LR
  M0[M0 source, license and scope] --> M1[M1 contract and task environment]
  M1 --> M2[M2 legacy starter, gateway and fixtures]
  M1 --> M3[M3 reference solution]
  M2 --> M4[M4 hidden verifier and upstream regression]
  M3 --> M4
  M4 --> M5[M5 mutation, clean model trial and audit]
  M5 --> M6[M6 final packaging and rerun]
```

The implementation order was not strictly linear: the reference, gateway and
starter were written before the final instruction was frozen, and the model trial
and mutation ran in parallel with documentation. The graph records logical
dependency, not a claim that each stage was serial.

## Milestones and checkpoints

| Milestone | Scope | Checkpoint evidence | Status |
|---|---|---|---|
| M0 | Confirm the public base, license, source commit, producer disclosure and no-real-data boundary. | `docs/SOURCES.md`; tieout `LICENSE`; upstream commit `d0d9d9b2...`; local 144-test run. | Complete |
| M1 | Freeze the v4.0.0 solver-facing contract and build the offline image contract. | `instruction.md`, `task.toml`, `environment/Dockerfile`, `environment/requirements.txt`, Node 20 tarball, wheelhouse and SHA-256 inventory; offline Node extraction; `docker build --network=none` succeeded. | Complete |
| M2 | Provide the deliberately incomplete `clearing` starter, the provided `settlement_gateway`, the real Mojaloop source/cases and Node harness, the v2.0.0 legacy sample + baseline fixture, visible smoke tests and synthetic fixtures. | `environment/app/src/clearing`, `environment/app/src/settlement_gateway`, `environment/app/vendor/mojaloop/central-settlement/`, `environment/app/tools/mojaloop-baseline/`, `environment/app/legacy/`, visible smoke tests; image runs 149 visible tests as uid 10000. | Complete |
| M3 | Implement the v4.0.0 reference without changing tieout, the gateway, the Mojaloop snapshot or the new Node harness: clearing, revisions, tieout reconciliation, seal, audit replay, v2.0.0 migration + incremental cut-over, gateway dispatch/ack/ledger verification, real-Mojaloop baseline, Python guard, failpoints and recovery. | `solution/clearing`; hidden suite 65/65; visible suite 149/149; real upstream Node 85/85; 144 upstream tests pass. | Complete |
| M4 | Put the hidden tests, gateway/Mojaloop/tool immutable copies and upstream tests behind an isolated verifier and validate through Harbor. | `tests/test.sh`, `tests/run_verifier.py`, `tests/test_hidden.py`, `tests/gateway_original/`, `tests/mojaloop_original/`, `tests/mojaloop_baseline_hashes.json`, `tests/tieout_original/`; `oracle-v4c` = 1.0 (209 passed), `nop-v4b` = 0.0 (52 failed, 157 passed). | Complete |
| M5 | Run mutation testing, a clean v4.0.0 model trial and an anti-cheating audit; update milestone, source and verification documents. | `docs/MUTATION_REPORT.md` (25/25 killed), `docs/MODEL_TRIAL.md` (v4.0.0 trial 8: 65/65), `docs/ANTI_CHEAT_AUDIT.md`; hardcoded fake 51/65 hidden failures. | Complete |
| M6 | Freeze the tree, generate the manifest, run the final archive oracle/nop and package the delivery. | `docs/MANIFEST.sha256`, final oracle/nop evidence, package archive, delivery text. | Complete |

## Recorded checkpoint results and commands

| Checkpoint | Command (from the task root) | Exit | Observed result |
|---|---|---:|---|
| Reference hidden | `PYTHONPATH=solution:environment/app/src python -m pytest -q tests/test_hidden.py` | 0 | 65 passed (Node 20) |
| Visible | `PYTHONPATH=src python -m pytest -q tests` (in `environment/app`) | 0 | 149 passed in 9.21 s |
| Oracle | `harbor run -p . -a oracle` | 0 | 1.0; 209 passed in 118.35 s; job 17 m 23 s (Node image build) |
| Nop | `harbor run -p . -a nop` | 0 | 0.0; 52 failed, 157 passed in 98.45 s; job 15 m 47 s |
| Hardcoded fake | hidden suite against the separate fake package | 1 | 51 failed, 14 passed; 149 visible passed |
| Mutation | `python mutation_test.py` | 0 | 25/25 selected mutants killed; baseline 65 passed |
| Clean v4.0.0 trial 8 | isolated workspace, task package/reference removed | n/a | 149 visible; 65/65 hidden; 16 m 37 s |
| Invalid v2 trial 4 | reference copied from outside workspace | n/a | excluded; not a trial result |

Each row's artifact is the file named in the command or the evidence under
`docs/evidence/`. Every shipped file's SHA-256 is recorded in
`docs/MANIFEST.sha256` (the manifest is generated from the final Linux LF tree and
excludes itself). The final archive SHA-256 is recorded in the delivery text and
the release note. The raw Harbor job directories are outside the task package;
the copied verifier stdout/reward files are under `docs/evidence/`.

## Reusable checkpoints

```bash
# Visible suite in the image, as the solver user.
python -m pytest -q tests

# Reference solution against the hidden clearing/migration/gateway suite.
PYTHONPATH=solution:environment/app/src python -m pytest -q tests/test_hidden.py

# Oracle and empty baselines through Harbor.
harbor run -p . -a oracle
harbor run -p . -a nop

# Candidate-relevant upstream regression (immutable copy).
pytest -q tests/tieout_original/tests

# Gateway protocol and commands.
python -m settlement_gateway --help
```

The final oracle/nop and mutation run use the package version recorded in
`docs/MANIFEST.sha256`. If the tree changes, re-run the checkpoints rather than
reusing these results.

## Dependency notes

- The migration depends on a real `clearing-state-v1` state and on the reference
  preserving the v2.0.0 run ids; it is not a file relabel.
- `dispatch` depends on a fully sealed window and on the real v2.0.0-style net
  positions; `gateway-verify` depends on the separate gateway database, spool and
  acknowledgement, not merely on the clearing state.
- The gateway is an independent process. Its failure boundaries
  (`after_ledger_before_ack`, `after_ack_before_cleanup`) and the clearing
  boundaries (`close_after_output`, `close_after_state`, `dispatch_after_outbox`,
  `dispatch_after_state`, `migrate_after_state`, `mojaloop_after_output`,
  `mojaloop_after_state`) are separate recovery points.
- `mojaloop-check` depends on a sealed window, the pinned Apache-2.0 Mojaloop
  facade/test case and the snapshot's participant rows. The total-only upstream
  guard and the per-participant completeness set are deliberately distinct; the
  paired-missing case is our extension.
- The randomized hidden test crosses all of these layers; it generated fresh
  windows, amounts, currencies and participant ids at run time.

