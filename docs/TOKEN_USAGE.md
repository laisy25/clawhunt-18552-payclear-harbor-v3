# Token, time and wait record

## v4.0.0 real old-pipeline execution addition

Production turn 14 (2026-12-30 10:48:06–13:24:59 +08:00): 163 responses; input
546,693; output 191,402; cache read 71,146,496; total processed 71,884,591. This
turn built the Node 20 execution harness, real upstream 85-assertion regression,
ordinary/FX baseline, incremental cut-over, BOM/test fixes, Harbor trials and the
clean trial orchestration. Production totals through turn 14: 1,006 responses;
input 4,719,272; output 1,108,327; cache read 502,216,960; total processed
508,044,559. The parent session remained open at extraction; this is a lower
bound.

Trial 8 (clean v4.0.0): 56 responses; input 105,368; output 110,564; cache read
9,469,952; total processed 9,685,884; 16 m 37 s. First hidden score 64/65; the
single failure was an optional `legacy_snapshots` output assertion not in the
contract; relaxed, then 65/65. The visible baseline fixture BOM was found and
fixed.

v4.0.0 oracle 209 passed (118.35 s; 17 m 23 s job with Node image build); nop
52 failed / 157 passed (98.45 s; 15 m 47 s job). v4.0.0 mutation 25/25; clean
trial 8 65/65. The 144 upstream tieout tests are included in the oracle count.

The production numbers come from the DSH runtime's per-response usage records.
`inputTokens` is uncached input, `outputTokens` is completion, `cacheReadTokens`
is cached context read and `totalTokens` is their sum. Because historical context
is cached on every step, `totalTokens` is cumulative processed context, not a
count of unique tokens. No value is estimated.

## Production totals

| Phase | Responses | Input | Output | Cached read | Total processed |
|---|---:|---:|---:|---:|---:|
| V1 production through 2026-12-29 15:56 +08:00 | 245 | 1,032,296 | 253,422 | 97,292,160 | 98,577,878 |
| V2 continuation (turn 3 remainder + turns 4–6) | 293 | 1,893,533 | 321,636 | 168,169,088 | 170,384,257 |
| V3 continuation (turns 7–9) | 178 | 286,280 | 207,692 | 86,474,752 | 87,982,059 |
| V3.1 continuation (turns 10–11) | 99 | 179,119 | 109,408 | 68,841,728 | 69,130,255 |
| Production turns 3–11 total | 815 | 3,391,228 | 884,158 | 419,722,240 | 423,997,626 |

The V2 continuation includes the v2.0.0 hardening and the tree recovery. The V3
continuation includes the v3.0.0 gateway/migration work and trial 6 orchestration.
The V3.1 continuation includes the controller-directed real Mojaloop integration,
the pending-bank compatibility fix, the Mojaloop cases/hidden tests, the v3.1
trial orchestration and v3.1 verification. The parent delivery session was still
open at extraction; the final production total is a lower bound.

## Model trial sessions

| Attempt | Responses | Start | End | Input | Output | Cached read | Total |
|---|---:|---|---|---:|---:|---:|---:|
| v1 attempt 1 (upstream failure) | 6 | 2026-12-29T15:03:44.741000+08:00 | 2026-12-29T15:08:13.093000+08:00 | 26,527 | 1,044 | 228,352 | 255,923 |
| v1 attempt 2 (17/18 hidden) | 20 | 2026-12-29T15:20:46.575000+08:00 | 2026-12-29T15:31:13.835000+08:00 | 18,858 | 74,555 | 1,739,008 | 1,832,421 |
| v1 attempt 3 (18/18 hidden) | 25 | 2026-12-29T15:38:19.586000+08:00 | 2026-12-29T15:53:35.809000+08:00 | 424,086 | 88,032 | 3,118,208 | 3,630,326 |
| v2 attempt 4 (invalid; reference copied) | — | 2026-12-29T17:12:00+08:00 | 2026-12-29T17:22:00+08:00 | — | — | — | — |
| v2 attempt 5 (32/32 hidden) | 40 | 2026-12-29T17:27:55.498000+08:00 | 2026-12-29T17:46:03.319000+08:00 | 61,523 | 132,383 | 5,276,672 | 5,470,578 |
| v3 attempt 6 (46/46 hidden) | 39 | 2026-12-29T20:55:00.595000+08:00 | 2026-12-29T21:15:48.259000+08:00 | 234,860 | 123,175 | 5,356,288 | 5,714,323 |
| v3.1 attempt 7 (55/55 hidden) | 61 | 2026-12-30T00:45:02.355000+08:00 | 2026-12-30T01:13:55.224000+08:00 | 103,308 | 162,321 | 11,659,008 | 11,924,637 |
| v4.0.0 attempt 8 (65/65 hidden) | 56 | 2026-12-30T12:19:07+08:00 | 2026-12-30T12:35:44+08:00 | 105,368 | 110,564 | 9,469,952 | 9,685,884 |

Attempt 1 ended with `PI_AI_ERROR: Upstream stream interrupted`; it is an
infrastructure failure, not a completed difficulty result. V1 attempts 2/3, v2
attempt 5, v3 attempt 6, v3.1 attempt 7 and v4.0.0 attempt 8 are independent
implementations. V2 attempt 4 is excluded because it copied reference files; its
usage is not counted. V3.1 attempt 7 first scored 51/54 because of three
implementation-specific output checks; those checks were relaxed and a
pinned-upstream-commit test was added. The final result is 55/55. V4.0.0 attempt 8
first scored 64/65 because an optional migration metadata field was asserted; the
assertion was relaxed, and the final result is 65/65. See
`docs/MODEL_TRIAL.md`.

## Wall-time checkpoints

- V1 oracle/nop: 162 passed / 13 failed; V1 final mutation 10/10.
- V2 oracle (`oracle-v2b`): 1 m 34 s; 176 passed. V2 nop: 1 m 16 s; 27 failed / 149 passed. V2 mutation 15/15.
- V3 oracle (`oracle-v3b`): 2 m 48 s; 190 passed. V3 nop: 2 m 12 s; 39 failed / 151 passed. V3 mutation 20/20.
- V3.1 oracle (`oracle-v31`): 3 m 21 s; 199 passed in 119.51 s. V3.1 nop: 2 m 45 s; 47 failed / 152 passed in 100.56 s.
- V3.1 reference hidden: 55 passed in 383.68 s.
- V3.1 visible: 149 passed in 9.21 s.
- V3.1 trial 7: 29 m 02 s, 55/55 hidden and 149/149 visible.
- V3.1 mutation: about 133 m; baseline 55 passed in 392.4 s; 23/23 killed. See `docs/MUTATION_REPORT.md` and `docs/mutation_results.json`.
- V4.0.0 oracle (`oracle-v4c`): 209 passed in 118.35 s; job 17 m 23 s including Node image build. V4.0.0 nop: 52 failed / 157 passed in 98.45 s.
- V4.0.0 reference hidden: 65 passed; actual upstream Node 85/85 assertions; visible 149 passed.
- V4.0.0 trial 8: 16 m 37 s, 65/65 hidden and 149/149 visible.
- V4.0.0 mutation: 25/25 killed; baseline 65 passed in 466.96 s. The full 25-mutant run was 24 applied kills plus one corrected single-mutant rerun, as recorded in `docs/MUTATION_REPORT.md`.
- V2 trial 4: about 10 m, invalid and excluded.
- Offline environment build: about 4 s after the base image was cached.

The raw machine-readable record is `docs/token_usage.json`.
