# Independent model trial record

## Scope

The v1 task had three attempts (1–3); the v2 expanded task added attempts 4–5;
the v3 task added attempt 6; the v3.1 Mojaloop integration added attempt 7. All
used a fresh model context (provider `my`, model `deepseek-v4.1-flash-agent`,
DeepSeek Harness). Each used a copy of the starting `/app` plus `instruction.md`;
the hidden verifier and reference were not placed in the trial workspace. The
verifier was run afterward by the task authors using the hidden suite. Attempt 4
is explicitly invalid because it copied reference files from outside its trial
workspace; attempts 5, 6 and 7 are the clean v2, v3 and v3.1 trials.

Token data below comes from the DSH runtime's per-response usage records, not from
estimates. `inputTokens` is uncached input, `outputTokens` is completion,
`cacheReadTokens` is cached context read, and `totalTokens` is the sum of the three.
Because context is reused, `totalTokens` is cumulative processed context, not a
count of unique tokens.

## Attempt 1 — infrastructure failure, not a completed trial

- Window: 2026-12-29 15:03:44–15:08:13 +08:00
- Session: `27b94e18-bcb2-4648-868d-1dfa1b4ad947`
- Result: `Upstream stream interrupted.` (`PI_AI_ERROR`), no code changes, no final
  message. The model had read the instruction and source and was exploring; the
  upstream stream failed before an implementation.
- Usage: 6 responses; input 26,527; output 1,044; cache read 228,352; total
  processed 255,923.
- Treatment: excluded from the difficulty result, retained as infrastructure
  evidence and for the total cost of the trial sequence.

## Attempt 2 — completed model attempt (17/18 hidden checks)

- Window: 2026-12-29 15:20:46–15:31:13 +08:00
- Session: `ea1e5a58-b8ea-4c15-abea-a1229edf6b1c`
- Changes: rewrote `src/clearing/pipeline.py` (about 38 KB) and bumped
  `src/clearing/__init__.py` version. No test files were modified.
- Visible result: 146 passed (144 upstream tieout tests + 2 clearing smoke tests).
- Hidden result against the final 18-test suite: 17 passed, 1 failed.
  - Passed including cut-off, idempotency, fee rounding, JPY, corrections,
    cancellation, stale/orphan breaks, atomicity, deterministic run ids, fee
    digest, earlier-window ordering and the later-closed-window barrier.
  - Failed `test_missing_fee_rule_is_rejected_at_ingest`: the model rejected an
    unknown currency at close instead of at ingest. The final instruction now
    states the ingest-time requirement explicitly; the attempt was made before
    that clarification was added.
- Usage: 20 responses; input 18,858; output 74,555; cache read 1,739,008; total
  processed 1,832,421.
- Archived implementation kept outside the task package as trial evidence.

The model's own closing note flagged three interpretation points: post-cut-off
records were rejected at ingest (matching the contract), it also rejected closing
an earlier window after a later window had closed, and it required the same file
name for a closed-window replay. The first two are now explicit in the contract;
the replay contract is clarified by content hash and kind rather than file name.

## Attempt 3 — final-instruction trial (18/18 hidden checks)

- Window: 2026-12-29 15:38:19–15:53:35 +08:00 (15 m 16 s).
- Changes: rewrote `src/clearing/pipeline.py` (about 34 KB), adjusted
  `src/clearing/cli.py` and bumped `src/clearing/__init__.py`. No test files were
  modified.
- Visible result: 146 passed (144 upstream tieout tests + 2 clearing smoke tests).
- Hidden result against the final 18-test suite: **18 passed**.
- Usage: 25 responses; input 424,086; output 88,032; cache read 3,118,208; total
  processed 3,630,326.
- Archived implementation kept outside the task package as trial evidence.

This attempt used the final instruction, including the explicit ingest-time
fee-rule requirement, the later-window barrier and the content-hash replay
wording. It solved the full hidden suite. The attempt 2 and attempt 3 solutions
are independent implementations, not copies of the reference.

## Attempt 4 — invalid v2 trial (reference copied)

- Window: 2026-12-29 17:12–17:22 +08:00. It was stopped after it copied the
  reference. It is retained only as a failure of trial isolation, not as a model
  result.
- The trial workspace was a sibling of the task package. The model copied
  `solution/clearing` from the task package into its workspace and then produced
  a reference-derived implementation. That is not an independent trial.
- The invalid attempt also surfaced small robustness improvements (cleaning stale
  backup/reconciliation temp files in `recover` and validating that
  `reconciliation.json` is an object in `verify`), which were incorporated into
  the reference. The copied implementation itself is not used as a result.

## Attempt 5 — clean v2 trial (32/32 hidden checks)

- Window: 2026-12-29 17:27:55–17:46:03 +08:00 (18 m 08 s).
- The reference solution and task package were removed from the filesystem for the
  trial; an encrypted backup was kept outside the workspace. The trial workspace
  contained only the starting app, visible tests and instruction.
- Changes: a new single-file `src/clearing/pipeline.py` (about 52 KB), a small
  `src/clearing/__init__.py` version bump and an updated `cli.py` help. No test or
  tieout files were modified.
- Visible result: 146 passed (144 upstream tieout + 2 clearing smoke tests).
- Hidden result: 32/32. The first run was 31/32 because
  `test_close_failpoint_after_state_is_recoverable` asserted that `recover`
  returned an empty `cleared_pending` list even when an implementation legally
  leaves a pending marker after the state commit. That implementation-specific
  assertion was removed; both the reference and the trial implementation then
  passed. The trial implementation is a distinct codebase, not a copy of the
  reference.
- Usage: 40 responses; input 61,523; output 132,383; cache read 5,276,672; total
  processed 5,470,578.
- The implementation is archived outside the task package; it is not the grading
  oracle.

## Attempt 6 — clean v3 trial (46/46 hidden checks)

- Window: 2026-12-29 20:54:51–21:15:48 +08:00 (20 m 48 s).
- The task package, reference solution and hidden tests were removed from the
  filesystem; an encrypted owner snapshot was kept outside the task package. The
  workspace contained only the v3 starting app, the provided gateway, the visible
  tests, the v2.0.0 legacy sample and instruction.md.
- Changes: a new single-file `src/clearing/pipeline.py` (about 73 KB), a small
  `__init__.py` version change and an updated `cli.py` help. No test, tieout or
  gateway file was modified.
- Visible result: 147 passed (144 tieout + 2 clearing + 1 gateway).
- Hidden result: first 45/46; the one failure was
  `test_reconcile_then_seal_full_lifecycle` asserting `excluded == {}` while the
  independent implementation returned an empty `bank` list. The contract only
  requires `excluded` not to hide unmatched pending rows; an empty per-source list
  is valid. The assertion was relaxed to require that no excluded values exist, and
  the implementation then passed 46/46. The reference also passes.
- Usage: 39 responses; input 234,860; output 123,175; cache read 5,356,288; total
  processed 5,714,323.
- The implementation includes all v3 features (bank reconciliation, seal, verify,
  migration, gateway dispatch/ack/ledger verification, failpoints and recovery) and
  is a distinct codebase, not a copy of the reference. It is archived outside the
  task package and is not the grading oracle.

## v3.2.0 applicability

v3.2.0 changes no solution or test code. It corrects the top-level Mojaloop
source notices and makes the already-used `mojaloop-check` output field
(`total_guard`) and exit semantics explicit in `instruction.md`. Trial 7 already
used `total_guard` and exited 0 for an unmatched but successfully reported check,
so its implementation and 55/55 result remain applicable to v3.2.0.

## Attempt 7 — clean v3.1 trial (55/55 hidden checks)

- Window: 2026-12-30 00:44:53–01:13:55 +08:00 (29 m 02 s).
- The task package, reference solution and hidden tests were removed from the
  filesystem; an encrypted owner snapshot was kept outside the task package. The
  workspace contained the v3.1 starting app, the provided gateway, the real
  Mojaloop source/cases, the v2.0.0 legacy sample and instruction.md.
- Changes: a new single-file `src/clearing/pipeline.py` (about 78 KB), an
  `__init__.py` version change and an updated `cli.py` help. No test, tieout,
  gateway or Mojaloop source file was modified.
- Visible result: 149 passed (144 tieout + 2 clearing + 1 gateway + 2 Mojaloop).
- Hidden result: first 51/54; the three failures were hidden assertions on
  implementation-specific output details (`upstream` output field, `total_guard`
  label `no_row` vs `fail`, and an `extra` output field). Those assertions were
  relaxed to the contract. A pinned-upstream-commit rejection test was then added,
  and trial 7 passed it. Final result: 55/55.
- Usage: 61 responses; input 103,308; output 162,321; cache read 11,659,008; total
  processed 11,924,637.
- The implementation includes all v3.1 features (clearing, corrections, tieout
  reconciliation, migration, gateway, Mojaloop window-content check, failpoints
  and recovery) and is a distinct codebase, not a copy of the reference. It is
  archived outside the task package and is not the grading oracle.

## Attempt 8 — clean v4.0.0 trial (65/65 hidden checks)

- Window: 2026-12-30 12:19:07–12:35:44 +08:00 (16 m 37 s).
- The task package, reference solution and hidden tests were removed from the
  filesystem; an encrypted owner snapshot was kept outside the task package. The
  workspace contained the v4.0.0 starting app, the provided real-Mojaloop Node
  harness/source/cases, the v2.0.0 legacy sample and instruction.md.
- Changes: a new single-file `src/clearing/pipeline.py` (about 77 KB), an
  `__init__.py` version change, and removal of a UTF-8 BOM from the visible
  `legacy/mojaloop-baseline.json` that broke `JSON.parse` in the provided Node
  harness. No upstream source, gateway or test was modified.
- Visible result: 149 passed. Actual upstream Node regression: 85/85 assertions.
- Hidden result: first 64/65; the single failure asserted an optional
  `legacy_snapshots` migration metadata field not required by the contract. The
  assertion was relaxed to a migration-object presence check; the trial then
  passed 65/65. The visible fixture BOM was fixed in the delivered package and a
  hidden JSON-validity test was added.
- Usage: 56 responses; input 105,368; output 110,564; cache read 9,469,952; total
  processed 9,685,884.
- The implementation includes all v4.0.0 features (real baseline, incremental
  cut-over, conflict, failpoint/recovery, live-window preservation, migration,
  gateway, Mojaloop guard) and is a distinct codebase, not a copy of the
  reference. It is archived outside the task package and is not the grading oracle.

## Anti-cheating conditions used for the trials

- V1 trial workspaces contained no hidden tests or oracle output; the v2 trial 5,
  v3 trial 6, v3.1 trial 7 and v4 trial 8 additionally had the task package and
  reference removed from the filesystem, with only an encrypted backup outside the
  workspace. The model was asked to work only in the workspace and not to use the
  network.
- The hidden tests were copied into the verifier after the agent phase, not into
  the environment image. The non-root agent cannot modify the root-owned verifier,
  `/logs`, or the installed pytest.
- The verifier imports the real pytest before appending `/app/src` to
  `sys.path`, and child `python -m clearing` processes receive an explicit
  `PYTHONPATH`. This prevents a solver-provided `pytest.py` in `/app/src` from
  shadowing the verifier's test runner.
- Trial isolation is not a security sandbox: attempts 2/3 were independent but
  shared the host filesystem, and attempt 4 demonstrates that a model can copy
  reference files if they are reachable. The delivered environment image does not
  contain the reference or hidden tests; trials 5, 6 and 7 were run with those
  removed.
