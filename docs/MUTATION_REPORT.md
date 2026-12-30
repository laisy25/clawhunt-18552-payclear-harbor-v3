# Mutation-test report

## Version tested

- Task package: `payment-clearing-harbor` 4.0.0
- Reference: `solution/clearing/` as recorded by `docs/MANIFEST.sha256`
- Hidden verifier: `tests/test_hidden.py` (65 tests)
- Original tieout verifier copy: `tests/tieout_original/tests` (144 tests)
- Run environment: Python 3.12.3, Node 20.18.1, pytest 9.2.0, rootless Docker 29.1.3, Harbor 0.31.0
- Final mutation run: 2026-12-30 (25 selected mutants)

## Result

- Baseline reference: **65 passed** (exit 0).
- Selected mutants: **25/25 killed**, 0 survived.
- The v4.0.0 mutants add the incremental cut-over behavior: a new legacy window
  must be merged, and a conflicting existing legacy window must be rejected. The
  v3.1.0 mutants cover the real-Mojaloop total guard, participant completeness and
  dispatch gate. The earlier mutants cover gateway dispatch/ack/ledger, migration
  conflict/idempotency, reconciliation, seal, audit replay and recovery.
- The 144 original tieout tests were run separately against the reference and the
  starting legacy code; both passed 144/144. The verifier runs both suites, plus the
  actual upstream Mojaloop 85-assertion regression and baseline.

## Mutant table

| Mutant | Change | Killed by | Time |
|---|---|---|---:|
| `cutoff-exclusive` | `occurred > cutoff` becomes `>=` | `test_cutoff_boundary` | 115.2 s |
| `fee-half-up` | half-even rounding becomes half-up | `test_fee_rounding_is_half_even` | 133.2 s |
| `closed-window-accepts-new-files` | closed-window guard disabled | `test_late_correction_after_seal_goes_to_next_window` | 92.6 s |
| `duplicate-positions-not-ignored` | identical duplicate position rows are appended | `test_missing_position_blocks_close_and_retry_succeeds` | 129.4 s |
| `correction-settles-full-again` | prior gross ignored when settling a correction | `test_correction_in_next_window_uses_delta` | 150.7 s |
| `orphan-position-breaks-dropped` | all position breaks skipped | `test_orphan_position_is_reported_as_break` | 127.7 s |
| `stale-transfer-breaks-dropped` | stale transfer rows not reported | `test_latest_revision_wins_and_stale_rows_break` | 155.9 s |
| `earlier-window-race-allowed` | earlier open-window barrier disabled | `test_earlier_open_window_must_close_first` | 175.4 s |
| `close-fee-digest-not-checked` | close accepts a changed fee schedule | `test_fee_schedule_digest_must_match_at_close` | 175.0 s |
| `run-id-depends-on-source-hashes` | source file hashes enter the run id | `test_shuffled_rows_produce_identical_core_outputs` | 140.9 s |
| `seal-accepts-unmatched-reconciliation` | unmatched reconciliation can be sealed | `test_reconcile_missing_bank_entry_blocks_seal_until_fixed` | 26.5 s |
| `reconcile-always-matched` | matched flag ignores tieout breaks/exclusions | `test_reconcile_missing_bank_entry_blocks_seal_until_fixed` | 25.5 s |
| `verify-skips-reconciliation-artifact` | verify ignores the reconciliation artifact | `test_reconcile_then_seal_full_lifecycle` | 21.2 s |
| `recover-does-not-clear-pending` | recover does not clear a pending-close marker | `test_close_failpoint_after_output_is_recoverable` | 110.6 s |
| `failpoint-ignored` | close ignores `CLEARING_FAILPOINT` | `test_close_failpoint_after_output_is_recoverable` | 112.3 s |
| `dispatch-without-seal` | dispatch an unsealed window | `test_dispatch_requires_a_sealed_window` | 190.3 s |
| `gateway-ack-status-not-checked` | accept a rejected gateway acknowledgement | `test_gateway_verify_detects_tampered_ack` | 254.7 s |
| `gateway-ledger-not-checked` | skip the aggregate gateway account-balance check | `test_gateway_verify_detects_tampered_ledger` | 262.9 s |
| `migrate-overwrites-conflict` | overwrite a target migrated from a different source | `test_migrate_rejects_a_conflicting_legacy_source` | 173.9 s |
| `migrate-rejects-repeat` | reject a repeated migration from the same source | `test_migrate_v2_state_then_close_and_verify` | 288.4 s |
| `mojaloop-total-guard-ignored` | treat the upstream total guard as passing for nonzero/no-row cases | `test_mojaloop_unbalanced_upstream_case_rejected` | 367.9 s |
| `mojaloop-participant-completeness-ignored` | ignore the per-participant completeness set check | `test_mojaloop_paired_missing_zero_sum_rejected` | 406.3 s |
| `mojaloop-dispatch-gate-ignored` | allow gateway dispatch after an unmatched Mojaloop check | `test_mojaloop_unbalanced_upstream_case_rejected` | 359.4 s |
| `migrate-incremental-no-merge` | incremental migration silently ignores a new legacy window | `test_mojaloop_incremental_merge_and_idempotent` | 530.7 s |
| `migrate-incremental-conflict-ignored` | incremental migration accepts a conflicting existing legacy window | `test_mojaloop_incremental_conflict_is_rejected` | 453.7 s |

The exact old/new source snippets, return codes and output tails are in
`docs/mutation_results.json`. The runner stops at the first failure; the killing
test is the first failing test in that run.

## How the mutation run was performed

The reference `clearing` package was copied to a temporary directory, one literal
source replacement was applied, and `tests/test_hidden.py` was run with
`PYTHONPATH` pointing at the mutant first and at the environment's `src` second.
The mutant was considered killed when pytest exited non-zero. The baseline run did
not use `-x`; mutant runs did.

The 2026-12-30 full run produced 24 kills. The `migrate-overwrites-conflict`
mutant's old snippet no longer matched the v4 default-conflict branch, so that
one was reported not applied. Its old/new target was corrected to model the
original overwrite bug (skip the default conflict and rebuild the target windows
from the source), and that single mutant was rerun against the same unchanged
reference. It is killed by
`test_migrate_rejects_a_conflicting_legacy_source`. No task code or hidden test
was edited by that correction.

The v4.0.0 run has 25/25 mutants: the v3.1 three Mojaloop compatibility mutants,
the 20 earlier delivery mutants and the two new incremental-cut-over mutants. The
actual upstream source/test files, Node tool and adapter tree are read-only
execution material and were not mutated; the Python clearing implementation and
migration code were the mutation targets.

## Limits

- The mutation run did not mutate the 144 upstream tieout tests, the actual
  Mojaloop source/test files, their implementation, or the Node baseline harness.
  Those are preserved baselines. The Python clearing implementation, migration
  and compatibility `mojaloop-check` path are what the solver implements and what
  was mutated.
- A killed mutant proves the selected hidden tests can distinguish that
  implementation change; it is not a proof that every possible wrong
  implementation is caught.
- The run was on the reference implementation, not on the model-trial
  implementations.
- The report records the package version at the time of the run. If code or tests
  change, this report must be regenerated.
