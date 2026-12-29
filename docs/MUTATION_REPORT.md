# Mutation-test report

## Version tested

- Task package: `payment-clearing-harbor` 3.0.0
- Reference: `solution/clearing/` as recorded by `docs/MANIFEST.sha256`
- Hidden verifier: `tests/test_hidden.py` (46 tests)
- Original tieout verifier copy: `tests/tieout_original/tests` (144 tests)
- Run environment: Python 3.12.3, pytest 9.2.0, rootless Docker 29.1.3, Harbor 0.31.0
- Final mutation run: 2026-12-29 about 22:45–23:39 +08:00 (about 54 m)

## Result

- Baseline reference: **46 passed** in 383.4 s (exit 0).
- Selected mutants: **20/20 killed**, 0 survived.
- The v3 mutants add the new cross-system decisions: dispatch without a seal,
  acknowledgement-status tampering, gateway account-balance integrity, migration
  source conflicts and migration idempotency, alongside the v2 reconciliation,
  seal, audit-replay and recovery mutants.
- The 144 original tieout tests were run separately against the reference and the
  starting legacy code; both passed 144/144. The verifier runs both suites for a
  reward.

## Mutant table

| Mutant | Change | Killed by | Time |
|---|---|---|---:|
| `cutoff-exclusive` | `occurred > cutoff` becomes `>=` | `test_cutoff_boundary` | 146.9 s |
| `fee-half-up` | half-even rounding becomes half-up | `test_fee_rounding_is_half_even` | 164.8 s |
| `closed-window-accepts-new-files` | closed-window guard disabled | `test_late_correction_after_seal_goes_to_next_window` | 106.4 s |
| `duplicate-positions-not-ignored` | identical duplicate position rows are appended | `test_missing_position_blocks_close_and_retry_succeeds` | 147.3 s |
| `correction-settles-full-again` | prior gross ignored when settling a correction | `test_correction_in_next_window_uses_delta` | 173.0 s |
| `orphan-position-breaks-dropped` | all position breaks skipped | `test_orphan_position_is_reported_as_break` | 144.8 s |
| `stale-transfer-breaks-dropped` | stale transfer rows not reported | `test_latest_revision_wins_and_stale_rows_break` | 185.8 s |
| `earlier-window-race-allowed` | earlier open-window barrier disabled | `test_earlier_open_window_must_close_first` | 187.0 s |
| `close-fee-digest-not-checked` | close accepts a changed fee schedule | `test_fee_schedule_digest_must_match_at_close` | 183.0 s |
| `run-id-depends-on-source-hashes` | source file hashes enter the run id | `test_shuffled_rows_produce_identical_core_outputs` | 154.7 s |
| `seal-accepts-unmatched-reconciliation` | unmatched reconciliation can be sealed | `test_reconcile_missing_bank_entry_blocks_seal_until_fixed` | 26.2 s |
| `reconcile-always-matched` | matched flag ignores tieout breaks/exclusions | `test_reconcile_missing_bank_entry_blocks_seal_until_fixed` | 28.4 s |
| `verify-skips-reconciliation-artifact` | verify ignores the reconciliation artifact | `test_reconcile_then_seal_full_lifecycle` | 22.4 s |
| `recover-does-not-clear-pending` | recover does not clear a pending-close marker | `test_close_failpoint_after_output_is_recoverable` | 123.9 s |
| `failpoint-ignored` | close ignores `CLEARING_FAILPOINT` | `test_close_failpoint_after_output_is_recoverable` | 121.2 s |
| `dispatch-without-seal` | dispatch an unsealed window | `test_dispatch_requires_a_sealed_window` | 226.6 s |
| `gateway-ack-status-not-checked` | accept a rejected gateway acknowledgement | `test_gateway_verify_detects_tampered_ack` | 301.7 s |
| `gateway-ledger-not-checked` | skip the aggregate gateway account-balance check | `test_gateway_verify_detects_tampered_ledger` | 272.8 s |
| `migrate-overwrites-conflict` | overwrite a target migrated from a different source | `test_migrate_rejects_a_conflicting_legacy_source` | 337.3 s |
| `migrate-rejects-repeat` | reject a repeated migration from the same source | `test_migrate_v2_state_then_close_and_verify` | 333.9 s |

The exact old/new source snippets, return codes and output tails are in
`docs/mutation_results.json`. The runner stops at the first failure; the killing
test is the first failing test in that run.

## How the mutation run was performed

The reference `clearing` package was copied to a temporary directory, one literal
source replacement was applied, and `tests/test_hidden.py` was run with
`PYTHONPATH` pointing at the mutant first and at the environment's `src` second.
The mutant was considered killed when pytest exited non-zero. The baseline run did
not use `-x`; mutant runs did. No mutant was edited after the final run.

The v2 run had 15/15 mutants. The v3 run added five gateway/migration mutants and
made the mutation runner's timeout compatible with the longer 46-test hidden
suite. One earlier v3 attempt reported `recover-does-not-clear-pending` as not
applied because the v2 source snippet no longer matched the rewritten v3
`recover`; the mutant was corrected to target the current `pending_close` guard and
the final run killed it. The final matrix above is the corrected run.

## Limits

- The mutation run did not mutate the 144 upstream tieout tests or their
  implementation. Those are treated as the preserved upstream baseline.
- A killed mutant proves the selected hidden tests can distinguish that
  implementation change; it is not a proof that every possible wrong
  implementation is caught.
- The run was done on the reference implementation, not on the model-trial
  implementations. It does not validate those independent implementations.
- The report records the package version at the time of the run. Later changes are
  limited to documentation and final re-runs; if code or tests change, this report
  must be regenerated.
