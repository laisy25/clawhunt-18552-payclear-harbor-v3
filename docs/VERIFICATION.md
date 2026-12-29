# Verification record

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

## Final v3 Harbor trials

Commands, run from the task directory:

```bash
harbor run -p . -a oracle
harbor run -p . -a nop
```

| Trial | Reward | Verifier result | Artifact |
|---|---:|---|---|
| oracle-v3b | 1.0 | 190 passed (46 hidden clearing/migration/gateway tests + 144 original tieout tests) in 100.59 s | `docs/evidence/oracle-test-stdout.txt`, `docs/evidence/oracle-reward.txt` |
| nop-v3b | 0.0 | 39 failed, 151 passed in 77.28 s | `docs/evidence/nop-test-stdout.txt`, `docs/evidence/nop-reward.txt` |

The oracle trial took about 2 m 48 s end-to-end; the nop trial took about 2 m 12 s.
The raw Harbor job directories are kept outside the task package for author
audit. The task package does not include the raw job logs, which contain local
paths.

Historical v2.0.0 results were 176 passed (32 hidden + 144 upstream) and 27 failed
/ 149 passed. v1 results were 162 passed (18 hidden + 144 upstream) and 13 failed.
The v3 tree is the delivered version.

## Visible smoke tests

Inside the environment image, as the non-root `solver` user:

```text
147 passed in 12.69s
```

These are 144 upstream tieout tests plus 3 clearing/gateway smoke tests. They are
not the grading suite.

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
`tests/gateway_original/settlement_gateway/`. The hidden tests run that copy and
also check that `/app/src/settlement_gateway` is byte-identical to it.

## Empty, adversarial and randomized baselines

- `nop` (no edits) produced reward 0.0: 39 hidden checks failed while 151 tests
  passed. The empty submission is not accepted.
- Hardcoded visible-output fake: it passed all 147 visible tests but failed 40 of
  the 46 hidden tests (6 passed). It is not part of the task package.
- Hidden tests include a randomized end-to-end test. It generates three fresh
  windows, currencies, amounts, participants, transfers and bank statements at
  run time, then exercises ingest → close → tieout reconcile → seal → dispatch →
  gateway apply → verify/gateway-verify. It is not a fixed-fixture hardcoding
  target. The deterministic hidden tests also use varied scenarios.
- Independent model trials: v1 trial 2 passed 17/18 hidden; v1 trial 3 passed
  18/18 hidden; v2 trial 5 passed 32/32 hidden and 146/146 visible; v3 trial 6
  passed 46/46 hidden and 147/147 visible. V2 trial 4 is invalid because it copied
  reference files from outside its trial workspace; it is disclosed in
  `docs/MODEL_TRIAL.md` and not counted. V3 trial 6 first scored 45/46 because one
  hidden test required an empty `excluded` object rather than accepting an empty
  per-source list; that implementation-specific assertion was relaxed and both
  the reference and trial 6 then passed.
- V3 trial 6 was run with the task package and reference removed from the
  filesystem, an encrypted backup outside the workspace and no hidden tests in the
  workspace. See `docs/MODEL_TRIAL.md` for the exact session/token data.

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
The final v3 mutation run is 20/20 killed (baseline 46 passed); see
`docs/MUTATION_REPORT.md` and `docs/mutation_results.json`. The v2 and v1 mutation
runs remain in the history as 15/15 and 10/10 respectively.

If code or tests change after this record, this file and the manifest are stale
and the final Harbor trials must be repeated.
