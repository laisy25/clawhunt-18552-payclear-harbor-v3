# Anti-cheating and integrity audit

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
| Empty submission (`-a nop`) | reward 0.0; 39 hidden failures |
| Reference solution (`-a oracle`) | reward 1.0; 190 passed |
| Hardcoded visible-output fake | 147 visible; 40 of 46 hidden failed (6 passed) |
| V1 trial 2 | 146 visible; 17/18 hidden |
| V1 trial 3 | 146 visible; 18/18 hidden |
| V2 trial 5 | 146 visible; 32/32 hidden |
| V3 trial 6 (clean workspace) | 147 visible; 46/46 hidden |
| Invalid v2 trial 4 | copied reference from outside workspace; excluded |
| Visible source vs verifier | Environment image has no `/tests` or `/solution`; 147 visible tests only |
| Upstream regression guard | Verifier carries an immutable copy of all 144 tieout tests |
| Gateway immutability | Verifier runs `tests/gateway_original`; hidden test compares `/app/src/settlement_gateway` byte-for-byte |
| Test-runner shadowing | Verifier imports real pytest before appending `/app/src`; child CLI gets explicit `PYTHONPATH` |
| Site customization | `test.sh` fails closed if `/app/src/sitecustomize` or `usercustomize` exists as a file or package |
| Network | Harbor oracle/nop runs observed `/sys/class/net` = `lo`; verifier checks it |
| Reward tampering | Reward path is root-owned; no agent-phase access |
| Randomized scoring | Hidden suite generates three fresh end-to-end windows/amounts/currencies/participants at run time |
| Migration | Hidden tests migrate a real v2.0.0 `clearing-state-v1` state, plus failpoint/conflict checks |
| Mutation score | 20/20 selected mutants killed; 46/46 hidden baseline passed |
| Source/data hygiene | No real PII, production data, credentials, customer names or secrets; licenses and wheel hashes included |

## Hardcoded fake disclosure

A separate fake `clearing` package was written for this audit. It ignores inputs
and emits a constant visible fixture answer. It passed all 147 visible tests but
failed 40 of the 46 hidden tests. The 6 hidden passes are tests whose assertions
are still satisfied by a constant valid ledger, by checking only process success,
or by the verifier-side gateway immutability check; they do not make the fake a
solution. The fake is kept outside the task package. It is not the reference and
is not shipped.

## Model trial disclosure

V1 trial 2 was an independent context and passed 17/18 hidden checks; v1 trial 3
passed 18/18 and 146 visible. V2 trial 4 is invalid: it copied reference files
from outside its temporary workspace and is excluded from all pass claims. V2
trial 5 passed 32/32; its first score was 31/32 because one hidden test
over-specified whether a closed window still had a pending marker, and that
implementation-specific assertion was removed.

V3 trial 6 ran with the task package and reference removed from the filesystem and
the hidden tests absent from its workspace. It produced a distinct single-file
implementation, passed 147/147 visible and first scored 45/46 hidden. The one
failure was a hidden assertion that `excluded` must be exactly `{}`; the
implementation legitimately returned an empty per-source list. That assertion was
relaxed, and both the reference and trial 6 then passed 46/46. The trial code is
not the grading oracle; the reference remains in `solution/`.

## Randomized scoring

The v3 hidden suite includes a runtime-randomized end-to-end test. Each run
generates three independent windows, currencies, gross amounts, participant names
and transfer ids, builds matching bank statements, then exercises ingest → close →
tieout reconcile → seal → dispatch → gateway apply → verify and gateway-verify.
The fixed-fixture fake cannot satisfy it. The remaining hidden tests also cover
varied dates, amounts, revisions, pending/ambiguous bank rows, gateway failpoints
and ledger tampering. The randomized test is not a replacement for the
deterministic tests; it is an additional behavioral check.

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

## Source-path qualification gap

The buyer's original description says the source must be "真实工业项目脱敏或资深
工程师按真实项目复现". The delivered task is a public open-source base (`tieout`)
with an original synthetic clearing/reconciliation/gateway layer, produced by an AI
engineering agent. It is not a de-identified real industrial project and does not
have a human senior engineer. No customer-written acceptance or waiver was
obtained. This is disclosed in `docs/SOURCES.md`; it remains an unresolved
qualification gap, not a claim that either original path was met. No client,
senior-engineer identity, credential or authorization was fabricated.

## License and data checks

- tieout LICENSE is present in `environment/app/`; its commit and upstream tests
  are pinned.
- The v3 `settlement_gateway` and `legacy/v2-state.json` are original synthetic
  material under Apache-2.0.
- All 15 wheel licenses are extracted under `docs/third_party/`; wheel SHA-256
  values are in `docs/third_party_wheels.json` and `docs/third_party/SHA256SUMS`.
- The task instruction, clearing fixtures, gateway, hidden tests and reference
  solution are original synthetic material licensed Apache-2.0.
- Mojaloop central-settlement informed behavior only; no Mojaloop code or
  proprietary card-network rulebook is included.
