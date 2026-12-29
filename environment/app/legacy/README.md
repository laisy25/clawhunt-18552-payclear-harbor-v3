# Legacy v2.0.0 state

`v2-state.json` is a real state file produced by the v2.0.0 clearing release. Its
schema is `clearing-state-v1`; it has one closed window, `2026-03-01`. The v2.0.0
reference and the state schema are also present in the public v2.0.0 repository.

The v3 refactor must accept such a file through `migrate --legacy-state ... --state
...`, preserve every window and its files/transfers/positions, add the new v3
fields, and allow `close`, `verify`, `reconcile`, `seal`, `dispatch` and
`gateway-verify` to continue from it. A second migration of the same legacy file
must be a no-op. A different legacy file must not overwrite a migrated state.

The schema is intentionally documented by example rather than by asking the
migrator to import the v2.0.0 implementation. The windows map contains the fields
shown in `v2-state.json`; the v3 migration must not maliciously reinterpret them.
