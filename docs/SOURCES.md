# Sources, licenses and producer disclosure

> v4.0.0 update: Node 20.18.1 now executes the unmodified Mojaloop
> central-settlement facade and upstream regression, and the package adds the real
> old-pipeline synthetic baseline and incremental cut-over. The v3.2.0 correction
> below is retained as history.
>
> v3.2.0 correction: the top-level `NOTICE`, `THIRD_PARTY_NOTICES.md` and
> `README.md` now consistently list the included Mojaloop source files and their
> Apache-2.0 license. The vendor directory and this document were already
> correct; the earlier top-level "no Mojaloop code" statements were a stale
> inconsistency and have been removed.

## Base implementation

| Item | Value |
|---|---|
| Project | tieout |
| Version | v0.1.0 |
| Commit | `d0d9d9b2d3eeea2469f3db427fb41b38ea6a4067` |
| Source | <https://github.com/Vinay-K-Rajith/tieout> |
| License | Apache-2.0 |
| Local verification | 144 original tests passed on Python 3.12.3 |
| Usage in this task | Source snapshot under `environment/app/src/tieout`, original tests under `environment/app/tests` and an immutable verifier copy under `tests/tieout_original/` |

The tieout source is used as the real, publicly available payment/bank
reconciliation engine. The v2 task also invokes tieout's real reconciler,
connectors and break semantics for the bank-statement stage. The v3 task adds an
original synthetic downstream settlement gateway and a v2.0.0-state migration. The
package is not a de-identified private production system, and no claim is made
that it is. The task follows the "real project reproduction" route: the base is a
real open-source financial project, while the clearing window contract, bank
reconciliation stage, settlement gateway, migration, audit replay, crash recovery,
synthetic data and reference solution are original work.

## Source-path gap against the buyer text

The buyer's original `description` says: "来源：真实工业项目脱敏或资深工程师按
真实项目复现". The delivered task does not fully satisfy either branch as
written:

- it is not a de-identified customer production project; it uses public
  open-source industrial code (`tieout` and, since v3.1.0,
  `mojaloop/central-settlement`) with an original synthetic clearing/
  reconciliation/gateway layer;
- the actual producer is an AI engineering agent, not a human senior engineer
  reproducing a real project;
- no customer-written acceptance or waiver of this source path was provided.

v3.1.0 included the real Apache-2.0 `mojaloop/central-settlement` facade, its
actual unbalanced/balanced close tests and license at fixed commit
`60ecdc261223cbb38d9c2e41dae9cd78488c7acf`. v4.0.0 now executes the **unmodified
`facade.js` and `facade.test.js` under vendored Node 20** with controlled
database/logger/model/support adapters: the upstream 85-assertion regression runs,
and the actual `close()` executes the ordinary + FX SQL branches, `tmp_swc_agg`,
the balance guard, grouped content writes and transaction callback. There is no
MySQL service; SQL is not executed by a real database. The Python
`mojaloop-check` remains a separate compatibility guard. This is real industrial
engineering execution of public source, not a customer production dataset and not
a claim that the public project is a de-identified customer system. The
paired-missing zero-total case is our explicit extension. No customer data,
production credentials or customer-written source waiver is present. The AI
producer and the public industrial sources are disclosed in the bid and in this
package; the buyer must accept this disclosed path or supply a compliant source.

## Real industrial project: Mojaloop central-settlement

| Item | Value |
|---|---|
| Project | mojaloop/central-settlement |
| Version | 17.5.0 (`package.json`) |
| Fixed commit | `60ecdc261223cbb38d9c2e41dae9cd78488c7acf` |
| Source | <https://github.com/mojaloop/central-settlement> |
| License | Apache-2.0 (`LICENSE.md` in the vendor directory) |
| Local files | `environment/app/vendor/mojaloop/central-settlement/` |
| Immutable verifier copy | `tests/mojaloop_original/central-settlement/` |

Included upstream engineering files:

- `src/models/settlementWindow/facade.js` — the real settlement-window facade.
  Lines 301-309 sum `participantPositionChange` in `tmp_swc_agg` and reject before
  aggregation when `ledgerTotal.balanced == null` or is not zero.
- `test/unit/models/settlementWindow/facade.test.js` — the real upstream unit
  tests. The close test at line 821 mocks `balanced: 1` and expects rejection; the
  successful close test at line 990 mocks `balanced: 0`.
- `LICENSE.md`, `package.json`, `PROVENANCE.md` and the derived `cases/*.json`
  snapshots.

Mapping from real engineering originals to task execution:

| Upstream original | Task material | Treatment |
|---|---|---|
| `facade.js` lines 301-309, pre-aggregation total guard | actual Node `close()` via `tools/mojaloop-baseline/`, plus `mojaloop_check()` compatibility guard | Real upstream JavaScript executes; controlled DB adapter supplies aggregate rows; no production DB rows |
| `facade.js` `participantPositionChange` aggregation keyed by participant/currency | synthetic `legacy/mojaloop-baseline.json` positions and baseline projection | Synthetic participants/amounts; the observed set is checked and migrated |
| `facade.js` ordinary transfer and `fxTransferFulfilment` SQL branches | actual Node `close()` trace; ordinary USD and FX JPY synthetic windows | Real SQL text/JS branches execute with controlled DB adapter; SQL is not run by MySQL; branch coverage recorded |
| `facade.test.js` line 821, `balanced: 1` rejection | actual Node `--selftest` 85/85 and `cases/unbalanced.json`; `mojaloop-check` cases | Actual upstream test runs; synthetic position case for the Python guard |
| `facade.test.js` line 990, `balanced: 0` success | actual Node `--selftest` and `cases/balanced.json` | Actual upstream test and synthetic snapshot |
| `facade.js` `balanced == null` branch | `vendor/.../cases/null.json` | Derived synthetic case; no upstream null test exists, marked as such |
| paired-missing zero-total case | hidden tests | Our extension beyond the upstream total-only guard; not claimed as upstream |
| MySQL/Knex/JS runtime and Mojaloop packages | Node 20 + controlled adapters; no MySQL service | Upstream facade/test execute; DB and support packages are adapters, not a real Mojaloop service |
| v2.0.0 `clearing-state-v1` baseline and incremental cut-over | `legacy/mojaloop-baseline.json`, baseline tool output, `migrate --incremental` | Synthetic old-pipeline projection; real facade validates each window |

The two public behavioral discussions PR #469 (closed discussion) and PR #490
(merged) informed the broader settlement-window behavior; the actual v4.0.0
evidence is the fixed source and the real Node-executed regression/baseline above. The project application background
page <https://mojaloop.io/system-integrator-directory/entry/1521/> is retained as
deployment context; it does not prove that this specific commit runs in a
particular live deployment.

## Original task material

The following are original to this order and are offered under Apache-2.0:

- `instruction.md`, `task.toml`, the legacy `clearing` package, synthetic CSVs,
  bank fixtures and YAML fee schedules, the hidden verifier tests, the reference
  `clearing` package, the `settlement_gateway` package and the documentation in
  this package. The v2 additions cover camt.053/camt.054 reconciliation through
  tieout, seal gating, audit replay, deterministic close failpoints and crash
  recovery. The v3 additions cover the v2.0.0-state migration, cross-process
  gateway dispatch/acknowledgement, gateway-ledger verification and their failure
  recovery. The gateway is an original synthetic system, not a third-party
  product. The v3.1.0 additions are the Python `mojaloop-check` replay harness,
  the synthetic upstream cases, the paired-missing extension and the corresponding
  hidden tests; the actual Mojaloop facade, test, license and package metadata are
  the third-party Apache-2.0 source listed above, not claimed as original. The
  v4.0.0 additions are the Node 20 offline execution harness/adapters, the real
  upstream 85-assertion regression, the synthetic ordinary/FX baseline and trace,
  the `migrate --incremental` cut-over path, the live-window preservation and the
  corresponding hidden tests. The Node runtime and tape/tapes/sinon test packages
  are third-party; their notices are in `THIRD_PARTY_NOTICES.md`.
- The task was produced with an AI engineering agent using DeepSeek Harness. It
  does not claim a real enterprise commission, a human senior-engineer identity or
  a professional credential. The actual producer is disclosed so the buyer can
  decide whether that meets its own qualification policy.

No real production data, personal data, valid credentials, customer names or
customer secrets are present. Transfer IDs, participants, windows and amounts are
synthetic. The only names/currencies used are ISO 4217 codes and neutral synthetic
participant labels.

## Runtime dependencies

The image builds from `python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2`
(`python:3.12-slim-bookworm`). The base image is not redistributed in the
lightweight package; it is pulled by that immutable digest or preloaded by the
evaluation environment.

All Python dependencies are supplied as cp312 wheels under
`environment/wheelhouse/`. `docs/third_party_wheels.json` records package,
version, declared license, wheel filename, SHA-256 and extracted license files.
`docs/third_party/` contains the license texts. The base tieout runtime needs
click, defusedxml, pydantic, pydantic-core and PyYAML. pytest and hypothesis are
included so the verifier and the original tieout tests can run with no network.

## How to obtain and verify the base

```bash
git clone https://github.com/Vinay-K-Rajith/tieout.git tieout
cd tieout
git checkout d0d9d9b2d3eeea2469f3db427fb41b38ea6a4067
python -m venv .venv
. .venv/bin/activate
pip install -e . pytest hypothesis
pytest -q
```

The expected local result is 144 passed. The task snapshot was extracted from the
same commit; the verifier keeps an additional immutable copy of those 144 tests so
that deleting or editing the visible tests does not hide a regression.

## Disclosure boundary

This is an AI-produced public-project reproduction, not a desensitized private
client project and not a human senior-engineer-authored case study. The task text
and output are source-traceable and contain synthetic data only. The buyer must
make its own qualification decision if "senior engineer" or "real production
project" is a mandatory credential rather than a quality description.
