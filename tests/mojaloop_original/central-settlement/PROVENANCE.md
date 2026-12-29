# Mojaloop central-settlement source provenance

This directory contains a fixed, unmodified excerpt of the public
`mojaloop/central-settlement` project. It is included as a real industrial
engineering source, not as customer production data.

- Project: <https://github.com/mojaloop/central-settlement>
- Version: 17.5.0 (`package.json`)
- Fixed commit: `60ecdc261223cbb38d9c2e41dae9cd78488c7acf`
- License: Apache-2.0 (`LICENSE.md` in this directory)
- Copyright: Mojaloop Foundation and listed contributors (see the source headers)

## Files

- `src/models/settlementWindow/facade.js`: the actual settlement-window facade.
  The `close` path reads `participantPositionChange` into `tmp_swc_agg`, sums
  `amount`, and rejects before aggregation when `ledgerTotal.balanced == null`
  or is not zero (source lines 301-309 at this commit).
- `test/unit/models/settlementWindow/facade.test.js`: the actual upstream unit
  tests, including the close case "close the specified open window will throw an
  error if debit/credit not balanced." (starts at line 821 at this commit, with a
  mocked `ledgerTotal.balanced` of 1) and the successful close case with mocked
  `balanced: 0`.
- `package.json`: version and repository metadata used to identify the snapshot.
- `LICENSE.md`: the Apache-2.0 license text.

The JavaScript facade depends on the project's Knex/MySQL database, Mojaloop
service packages and its own runtime. Those are not installed in this Python
image and are not required for the task. The facade and its test are retained as
the authoritative source; the task's executable Python `mojaloop-check` port
replays the same observable guard and the upstream regression case on synthetic
positions. It does not claim to run the whole Mojaloop service.

## Derived executable cases

`cases/balanced.json`, `cases/unbalanced.json` and `cases/null.json` are
**synthetic position snapshots** built to reproduce the observable upstream test
cases. They are not copied production data.

- `unbalanced.json` has a mocked upstream `balanced: 1`, a synthetic position
  set summing to 1, and is expected to be rejected by the pre-aggregation guard.
- `balanced.json` has a mocked upstream `balanced: 0`, a synthetic position set
  summing to 0, and is expected to pass.
- `null.json` has a mocked upstream `balanced: null`, no participating rows and
  is expected to be rejected because the aggregate returned no row.
- The task also tests a paired-missing snapshot: its sum is still zero but two
  expected participants are absent. This is an **extension beyond** the upstream
  total-only guard, motivated by the fact that a zero total does not prove data
  completeness.

The mapping from the upstream files to the task is recorded in
`docs/SOURCES.md`. No real participant, account, transfer or production dataset
is included.
